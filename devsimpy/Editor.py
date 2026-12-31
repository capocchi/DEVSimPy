# -*- coding: utf-8 -*- # noqa: UP009

"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# Editor.py ---
#                     --------------------------------
#                            Copyright (c) 2020
#                    L. CAPOCCHI (capocchi@univ-corse.fr) & T. Ville
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                        last modified: 03/15/2020
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GLOBAL VARIABLES AND FUNCTIONS
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
"""

import wx
import os
import sys
import keyword
import zipfile
import threading
import re
import codecs
import tabnanny
import builtins
import types
import traceback
import collections

import subprocess
import requests
import time

OLLAMA_PORT = 11434
OLLAMA_MODEL = "mistral"
OLLAMA_SERVER_CMD = ["ollama", "serve"]

import inspect

from tempfile import gettempdir, TemporaryDirectory
from wx import stc
from AIAdapter import AdapterFactory, ChatGPTDevsAdapter, LMStudioDevsAdapter, OllamaDevsAdapter

from Decorators import redirectStdout
from Utilities import path_to_module, printOnStatusBar, load_and_resize_image
from AIPrompterDialog import AIPrompterDialog
from AIFileContext import (
	AIFileError,
	compose_prompt,
	load_attachment,
	summarize_attachments,
)

import ReloadModule
import ZipManager

# Import AI_SessionMixin directly to avoid circular import through Mixins/__init__.py
_mixin_path = os.path.join(os.path.dirname(__file__), 'Mixins', 'AI_SessionMixin.py')
if os.path.exists(_mixin_path):
    import importlib.util
    _spec = importlib.util.spec_from_file_location("AI_SessionMixin", _mixin_path)
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    AI_SessionMixin = _module.AI_SessionMixin
else:
    # Fallback for development
    from Mixins.AI_SessionMixin import AI_SessionMixin

_ = wx.GetTranslation

# Turn on verbose mode
tabnanny.verbose = 1

if wx.Platform == "__WXMSW__":
	faces = {
		"times": "Times New Roman",
		"mono": "Courier New",
		"helv": "Arial",
		"other": "Comic Sans MS",
		"size": 10,
		"size2": 8,
	}
elif wx.Platform == "__WXMAC__":
	faces = {
		"times": "Times New Roman",
		"mono": "Monaco",
		"helv": "Arial",
		"other": "Comic Sans MS",
		"size": 12,
		"size2": 10,
	}
else:
	faces = {
		"times": "Times",
		"mono": "Courier",
		"helv": "Helvetica",
		"other": "new century schoolbook",
		"size": 12,
		"size2": 10,
	}

wx.SystemSettings_GetColour = wx.SystemSettings.GetColour


#################################################################
###
###		GENERAL FUNCTIONS
###
#################################################################


### NOTE: Editor.py :: isError 				=> check if file is well-formed and if requirements are corrects
def isError(scriptlet):
	"""Check if the scriptlet is well-formed and if requirements are corrects"""
	try:
		code = compile(scriptlet, "<string>", "exec")
		exec(code)  # noqa: S102
	except Exception as info:  
		return info
	else:
		return False


### NOTE: Editor.py :: getObjectFromString	=> todo
def getObjectFromString(scriptlet):
	"""Get the object from a scriptlet string."""

	assert scriptlet != ""

	# Compile the scriptlet.
	try:
		code = compile(scriptlet, "<string>", "exec")
	except Exception as info:  
		### Add line number to the error trace
		for frame in traceback.extract_tb(sys.exc_info()[2]):
			_, lineno, _, _ = frame
		L = list(info.args)
		L.append("line %i" % lineno)  # noqa: UP031
		info.args = tuple(L)
		return info

	else:
		# Create the new 'temp' module.
		temp = types.ModuleType("temp")
		sys.modules["temp"] = temp

		### there is syntaxe error ?
		try:
			exec(code, temp.__dict__)  # noqa: S102

		except Exception as info:  
			### Add line number to the error trace
			for frame in traceback.extract_tb(sys.exc_info()[2]):
				_, lineno, _, _ = frame
			L = list(info.args)
			L.append("line %i" % lineno)  # noqa: UP031
			info.args = tuple(L)

			return info

		else:
			classes = inspect.getmembers(temp, callable)
			for name, value in classes:
				if value.__module__ == "temp":
					# Create the instance.
					try:
						return eval(f"temp.{name}")()

					except Exception as info:  
						### Add line number to the error trace
						for frame in traceback.extract_tb(sys.exc_info()[2]):
							_, lineno, _, _ = frame
						L = list(info.args)
						L.append("line %i" % lineno)  # noqa: UP031
						info.args = tuple(L)

						return info


### NOTE: Editor.py :: GetEditor 			=> Return the appropriate Editor
def GetEditor(parent, id, title="", obj=None, **kwargs):
	"""Factory Editor
	@param: parent
	@param: id
	@param: title
	@param: obj
	@param: file_type
	"""

	if "file_type" in list(kwargs.keys()):
		file_type = kwargs["file_type"]

		if file_type == "test":
			editor = TestEditor(parent, id, title)
		elif file_type == "block":
			editor = BlockEditor(parent, id, title, obj)
		else:
			editor = GeneralEditor(parent, id, title)
	else:
		editor = GeneralEditor(parent, id, title)

	return editor

#################################################################
###
###		GENERAL CLASSES
###
#################################################################

class TestSearchCtrl(wx.SearchCtrl):
	maxSearches = 5

	def __init__(
		self,
		parent,
		id=-1,
		value="",
		pos=wx.DefaultPosition,
		size=wx.DefaultSize,
		style=0,
		doSearch=None,
	):
		style |= wx.TE_PROCESS_ENTER
		wx.SearchCtrl.__init__(self, parent, id, value, pos, size, style)
		self.Bind(wx.EVT_TEXT_ENTER, self.OnTextEntered)
		self.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, self.OnTextEntered)
		self.Bind(wx.EVT_MENU_RANGE, self.OnMenuItem, id=1, id2=self.maxSearches)
		self.doSearch = doSearch
		self.searches = []

	def OnTextEntered(self, evt):
		text = self.GetValue()
		if self.doSearch(text):
			self.searches.append(text)
			if len(self.searches) > self.maxSearches:
				del self.searches[0]
			self.SetMenu(self.MakeMenu())
		self.SetValue("")

	def OnMenuItem(self, evt):
		text = self.searches[evt.GetId() - 1]
		self.doSearch(text)

	def MakeMenu(self):
		menu = wx.Menu()
		item = menu.Append(-1, _("Recent Searches"))
		item.Enable(False)
		for idx, txt in enumerate(self.searches):
			if txt != "":
				menu.Append(1 + idx, txt)
		return menu


### NOTE: PythonSTC << stc.StyledTextCtrl :: todo
class PythonSTC(stc.StyledTextCtrl):
	"""PythonSTC << stc.StyledTextCtrl"""

	fold_symbols = 2

	### NOTE: PythonSTC:: constructor => __init__(self, parent, ID, pos=wx.DefaultPosition, size=wx.DefaultSize, style=0)
	def __init__(self, parent, ID, pos=wx.DefaultPosition, size=wx.DefaultSize, style=0):
		"""Constructor."""
		stc.StyledTextCtrl.__init__(self, parent, ID, pos, size, style)

		# Do we want to automatically pop up command completion options?
		self.autoComplete = True
		self.autoCompleteIncludeMagic = True
		self.autoCompleteIncludeSingle = True
		self.autoCompleteIncludeDouble = True
		self.autoCompleteCaseInsensitive = True
		self.AutoCompSetIgnoreCase(self.autoCompleteCaseInsensitive)
		self.autoCompleteAutoHide = False
		self.AutoCompSetAutoHide(self.autoCompleteAutoHide)
		self.AutoCompStops(" .,;:([)]}'\"\\<>%^&+-=*/|`")

		self.CmdKeyAssign(ord("B"), stc.STC_SCMOD_CTRL, stc.STC_CMD_ZOOMIN)
		self.CmdKeyAssign(ord("N"), stc.STC_SCMOD_CTRL, stc.STC_CMD_ZOOMOUT)

		self.SetLexer(stc.STC_LEX_PYTHON)
		self.SetKeyWords(0, " ".join(keyword.kwlist))

		self.SetProperty("fold", "1")
		self.SetProperty("tab.timmy.whinge.level", "1")
		self.SetMargins(0, 0)

		self.SetViewWhiteSpace(False)
		self.SetBufferedDraw(False)
		self.SetViewEOL(True)
		self.SetEOLMode(stc.STC_EOL_CRLF)

		self.SetEdgeMode(stc.STC_EDGE_BACKGROUND)
		self.SetEdgeColumn(78)

		# Setup a margin to hold fold markers
		self.SetMarginType(2, stc.STC_MARGIN_SYMBOL)
		self.SetMarginMask(2, stc.STC_MASK_FOLDERS)
		self.SetMarginSensitive(2, True)
		self.SetMarginWidth(2, 12)

		if self.fold_symbols == 0:
			# Arrow pointing right for contracted folders, arrow pointing down for expanded
			self.MarkerDefine(stc.STC_MARKNUM_FOLDEROPEN, stc.STC_MARK_ARROWDOWN, "black", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDER, stc.STC_MARK_ARROW, "black", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERSUB, stc.STC_MARK_EMPTY, "black", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERTAIL, stc.STC_MARK_EMPTY, "black", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDEREND, stc.STC_MARK_EMPTY, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDEROPENMID, stc.STC_MARK_EMPTY, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERMIDTAIL, stc.STC_MARK_EMPTY, "white", "black")

		elif self.fold_symbols == 1:
			# Plus for contracted folders, minus for expanded
			self.MarkerDefine(stc.STC_MARKNUM_FOLDEROPEN, stc.STC_MARK_MINUS, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDER, stc.STC_MARK_PLUS, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERSUB, stc.STC_MARK_EMPTY, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERTAIL, stc.STC_MARK_EMPTY, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDEREND, stc.STC_MARK_EMPTY, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDEROPENMID, stc.STC_MARK_EMPTY, "white", "black")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERMIDTAIL, stc.STC_MARK_EMPTY, "white", "black")

		elif self.fold_symbols == 2:
			# Like a flattened tree control using circular headers and curved joins
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDEROPEN, stc.STC_MARK_CIRCLEMINUS, "white", "#404040"
			)
			self.MarkerDefine(stc.STC_MARKNUM_FOLDER, stc.STC_MARK_CIRCLEPLUS, "white", "#404040")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERSUB, stc.STC_MARK_VLINE, "white", "#404040")
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDERTAIL, stc.STC_MARK_LCORNERCURVE, "white", "#404040"
			)
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDEREND, stc.STC_MARK_CIRCLEPLUSCONNECTED, "white", "#404040"
			)
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDEROPENMID, stc.STC_MARK_CIRCLEMINUSCONNECTED, "white", "#404040"
			)
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDERMIDTAIL, stc.STC_MARK_TCORNERCURVE, "white", "#404040"
			)

		elif self.fold_symbols == 3:
			# Like a flattened tree control using square headers
			self.MarkerDefine(stc.STC_MARKNUM_FOLDEROPEN, stc.STC_MARK_BOXMINUS, "white", "#808080")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDER, stc.STC_MARK_BOXPLUS, "white", "#808080")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERSUB, stc.STC_MARK_VLINE, "white", "#808080")
			self.MarkerDefine(stc.STC_MARKNUM_FOLDERTAIL, stc.STC_MARK_LCORNER, "white", "#808080")
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDEREND, stc.STC_MARK_BOXPLUSCONNECTED, "white", "#808080"
			)
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDEROPENMID, stc.STC_MARK_BOXMINUSCONNECTED, "white", "#808080"
			)
			self.MarkerDefine(
				stc.STC_MARKNUM_FOLDERMIDTAIL, stc.STC_MARK_TCORNER, "white", "#808080"
			)

		self.Bind(stc.EVT_STC_UPDATEUI, self.OnUpdateUI)
		self.Bind(stc.EVT_STC_MARGINCLICK, self.OnMarginClick)

		# Make some styles,  The lexer defines what each style is used for, we
		# just have to define what each style looks like.  This set is adapted from
		# Scintilla sample property files.

		# Global default styles for all languages
		self.StyleSetSpec(stc.STC_STYLE_DEFAULT, "face:%(helv)s,size:%(size)d" % faces)  # noqa: UP031
		# self.StyleSetSpec(STC_CODE_ERROR, 'fore:#FF0000,back:#FFFF00,size:%(size)d' % faces)
		# self.StyleSetSpec(STC_CODE_SEARCH_RESULT, 'fore:#FFFFFF,back:#FFA500,size:%(size)d' % faces)

		self.StyleClearAll()  # Reset all to be like the default

		# Global default styles for all languages
		self.StyleSetSpec(stc.STC_STYLE_DEFAULT, "face:%(helv)s,size:%(size)d" % faces)  # noqa: UP031
		self.StyleSetSpec(
			stc.STC_STYLE_LINENUMBER, "back:#C0C0C0,face:%(helv)s,size:%(size2)d" % faces # noqa: UP031
		)  
		self.StyleSetSpec(stc.STC_STYLE_CONTROLCHAR, "face:%(other)s" % faces)  # noqa: UP031
		self.StyleSetSpec(stc.STC_STYLE_BRACELIGHT, "fore:#FFFFFF,back:#0000FF,bold")
		self.StyleSetSpec(stc.STC_STYLE_BRACEBAD, "fore:#000000,back:#FF0000,bold")

		# Python styles
		# Default
		self.StyleSetSpec(stc.STC_P_DEFAULT, "fore:#000000,face:%(helv)s,size:%(size)d" % faces)  # noqa: UP031
		# Comments
		self.StyleSetSpec(
			stc.STC_P_COMMENTLINE, "fore:#007F00,face:%(other)s,size:%(size)d" % faces # noqa: UP031
		)  
		# Number
		self.StyleSetSpec(stc.STC_P_NUMBER, "fore:#007F7F,size:%(size)d" % faces)  # noqa: UP031
		# String
		self.StyleSetSpec(stc.STC_P_STRING, "fore:#7F007F,face:%(helv)s,size:%(size)d" % faces)  # noqa: UP031
		# Single quoted string
		self.StyleSetSpec(stc.STC_P_CHARACTER, "fore:#7F007F,face:%(helv)s,size:%(size)d" % faces)  # noqa: UP031
		# Keyword
		self.StyleSetSpec(stc.STC_P_WORD, "fore:#00007F,bold,size:%(size)d" % faces)  # noqa: UP031
		# Triple quotes
		self.StyleSetSpec(stc.STC_P_TRIPLE, "fore:#7F0000,size:%(size)d" % faces)  # noqa: UP031
		# Triple double quotes
		self.StyleSetSpec(stc.STC_P_TRIPLEDOUBLE, "fore:#7F0000,size:%(size)d" % faces)  # noqa: UP031
		# Class name definition
		self.StyleSetSpec(stc.STC_P_CLASSNAME, "fore:#0000FF,bold,underline,size:%(size)d" % faces)  # noqa: UP031
		# Function or method name definition
		self.StyleSetSpec(stc.STC_P_DEFNAME, "fore:#007F7F,bold,size:%(size)d" % faces)  # noqa: UP031
		# Operators
		self.StyleSetSpec(stc.STC_P_OPERATOR, "bold,size:%(size)d" % faces)  # noqa: UP031
		# Identifiers
		self.StyleSetSpec(stc.STC_P_IDENTIFIER, "fore:#000000,face:%(helv)s,size:%(size)d" % faces)  # noqa: UP031
		# Comment-blocks
		self.StyleSetSpec(stc.STC_P_COMMENTBLOCK, "fore:#7F7F7F,size:%(size)d" % faces)  # noqa: UP031
		# End of line where string is not closed
		self.StyleSetSpec(
			stc.STC_P_STRINGEOL, "fore:#000000,face:%(mono)s,back:#E0C0E0,eol,size:%(size)d" % faces  # noqa: UP031

		) 
		self.SetCaretForeground("BLUE")

		# Associer les événements clavier
		self.Bind(wx.EVT_KEY_UP, self.on_key_up)

		# Analyse statique
		self.classes = {}  # nom_classe -> set(attributs/méthodes)
		self.instances = {}  # nom_instance -> nom_classe

	# ------------------ Ollama ------------------
	def start_ollama_server(self):
		try:
			self.ollama_process = subprocess.Popen(
				OLLAMA_SERVER_CMD, stdout=subprocess.PIPE, stderr=subprocess.PIPE
			)
			# Attendre qu'il soit prêt dans un thread
			threading.Thread(target=self.wait_for_server, daemon=True).start()
		except Exception as e:  
			print(_("Ollama startup error:"), e)

	def wait_for_server(self, timeout=10):
		url = f"http://localhost:{OLLAMA_PORT}/api/generate"
		start = time.time()
		while time.time() - start < timeout:
			try:
				requests.get(url, timeout=0.5)
			except requests.exceptions.RequestException:
				time.sleep(0.5)
			else:
				self.ollama_ready = True
				print("Serveur Ollama prêt !")
				return
		print(_("Unable to connect to the Ollama server."))
		self.ollama_ready = False

	def fetch_ollama_suggestions(self, prompt, length):
		if not self.ollama_ready:
			return

		def worker():
			try:
				response = requests.post(
					f"http://localhost:{OLLAMA_PORT}/api/generate",
					json={"model": OLLAMA_MODEL, "prompt": prompt},
					timeout=30,  # plus long
				)
				response.raise_for_status()
				text = response.json().get("text", "").strip()
				if text:
					self.AutoCompShow(length, text)
			except requests.exceptions.ReadTimeout:
				# Timeout temporaire, on ignore
				pass
			except Exception as e:  
				print(_("Ollama Error:"), e)

		threading.Thread(target=worker, daemon=True).start()

	# ------------------ Analyse statique ------------------
	def update_classes_and_instances(self):
		self.classes.clear()
		self.instances.clear()
		text = self.GetText()
		lines = text.splitlines()

		class_name = None
		indent_level = 0
		for line in lines:
			stripped = line.strip()
			# Début d'une classe
			class_match = re.match(r"class\s+(\w+)\s*[:\(]", stripped)
			if class_match:
				class_name = class_match.group(1)
				self.classes[class_name] = set()
				indent_level = len(line) - len(line.lstrip())
				continue
			# Fin de classe
			if class_name and (len(line) - len(line.lstrip()) <= indent_level and stripped):
				class_name = None
			if class_name:
				# Méthodes
				method_match = re.match(r"def\s+(\w+)\s*\(", stripped)
				if method_match:
					self.classes[class_name].add(method_match.group(1))
				# Attributs existants
				attr_match = re.match(r"self\.(\w+)", stripped)
				if attr_match:
					self.classes[class_name].add(attr_match.group(1))

		# Détection instances
		for m in re.finditer(r"(\w+)\s*=\s*(\w+)\s*\(", text):
			var_name, cls_name = m.groups()
			if cls_name in self.classes:
				self.instances[var_name] = cls_name

	def get_current_class(self, pos):
		text_up_to_pos = self.GetTextRange(0, pos)
		lines = text_up_to_pos.splitlines()
		class_name = None
		indent_level = 0
		for line in lines:
			stripped = line.strip()
			class_match = re.match(r"class\s+(\w+)\s*[:\(]", stripped)
			if class_match:
				class_name = class_match.group(1)
				indent_level = len(line) - len(line.lstrip())
				continue
			if class_name and (len(line) - len(line.lstrip()) <= indent_level and stripped):
				class_name = None
		return class_name

	# ------------------ Événement frappe ------------------
	def on_key_up(self, event):
		"""On key up event handler for auto-completion.

		Args:
			event: _key up event
		"""
		key = event.GetKeyCode()

		if (65 <= key <= 90) or (97 <= key <= 122) or key in (ord("_"), ord(".")):
			pos = self.GetCurrentPos()
			start = self.WordStartPosition(pos, True)
			length = pos - start
			current_word = self.GetTextRange(start, pos)

			self.update_classes_and_instances()

			final_suggestions = []

			# --- CAS SPECIAL : self. ---
			if current_word.startswith("self."):
				prefix = current_word.split(".", 1)[1]  # ce qui est après self.
				cls_name = self.get_current_class(pos)
				if cls_name and cls_name in self.classes:
					candidates = self.classes[cls_name]
					# On ne garde que ce qui commence par le préfixe
					final_suggestions = sorted([c for c in candidates if c.startswith(prefix)])
					length = len(prefix)

			# --- CAS GENERAL ---
			# else:
			# 	suggestions = set(keyword.kwlist)
			# 	words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", self.GetText()))
			# 	suggestions |= words
			# 	final_suggestions = sorted(suggestions)

			# Affiche uniquement si on a quelque chose à proposer
			if final_suggestions:
				self.AutoCompShow(length, " ".join(final_suggestions))

			# Appel IA avec délai pour ne pas spammer
			# self.last_key_time = time.time()
			# threading.Thread(target=self.delayed_ia_call, args=(current_word, length), daemon=True).start()

		event.Skip()

	def delayed_ia_call(self, current_word, length):
		time.sleep(self.ia_delay)
		# Si aucune frappe depuis le délai
		if time.time() - self.last_key_time >= self.ia_delay:
			prompt = f"Complete the following Python code: {current_word}\n"
			self.fetch_ollama_suggestions(prompt, length)

	# NOTE: PythonSTC :: __str__		=> String representation of the class
	@classmethod
	def __str__(cls):
		attrs = [("fold_symbols", "integer")]
		class_name = "PythonSTC"
		parent = "stc.StyledTextCtrl"
		methods = [
			("__init__", "self, parent, ID, pos, size, style"),
			("FoldAll", "self"),
			("Expand", "self, line, doExpand, force, visLevels, level"),
			("OnUpdateUI", "self, event"),
			("OnMarginClick", "self, event"),
		]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)

	### NOTE: PythonSTC :: OnUpdateUI 			=> Event for update user interface
	def OnUpdateUI(self, evt):

		# If the auto-complete window is up let it do its thing.
		if self.AutoCompActive() or self.CallTipActive():
			return

		# check for matching braces
		braceAtCaret = -1
		braceOpposite = -1
		charBefore = None
		caretPos = self.GetCurrentPos()

		if caretPos > 0:
			charBefore = self.GetCharAt(caretPos - 1)
			styleBefore = self.GetStyleAt(caretPos - 1)

		# check before
		if charBefore and chr(charBefore) in "[]{}()" and styleBefore == stc.STC_P_OPERATOR:
			braceAtCaret = caretPos - 1

		# check after
		if braceAtCaret < 0:
			charAfter = self.GetCharAt(caretPos)
			styleAfter = self.GetStyleAt(caretPos)

			if charAfter and chr(charAfter) in "[]{}()" and styleAfter == stc.STC_P_OPERATOR:
				braceAtCaret = caretPos

		if braceAtCaret >= 0:
			braceOpposite = self.BraceMatch(braceAtCaret)

		if braceAtCaret != -1 and braceOpposite == -1:
			self.BraceBadLight(braceAtCaret)
		else:
			self.BraceHighlight(braceAtCaret, braceOpposite)

	### NOTE: PythonSTC :: OnMarginClick 		=> Event for click on margin
	def OnMarginClick(self, evt):
		# fold and unfold as needed
		if evt.GetMargin() == 2:
			if evt.GetShift() and evt.GetControl():
				self.FoldAll()
			else:
				lineClicked = self.LineFromPosition(evt.GetPosition())

				if self.GetFoldLevel(lineClicked) & stc.STC_FOLDLEVELHEADERFLAG:
					if evt.GetShift():
						self.SetFoldExpanded(lineClicked, True)
						self.Expand(lineClicked, True, True, 1)
					elif evt.GetControl():
						if self.GetFoldExpanded(lineClicked):
							self.SetFoldExpanded(lineClicked, False)
							self.Expand(lineClicked, False, True, 0)
						else:
							self.SetFoldExpanded(lineClicked, True)
							self.Expand(lineClicked, True, True, 100)
					else:
						self.ToggleFold(lineClicked)

	### NOTE: PythonSTC :: FoldAll 			=> Fold entire code
	def FoldAll(self):
		lineCount = self.GetLineCount()
		expanding = True

		# find out if we are folding or unfolding
		for lineNum in range(lineCount):
			if self.GetFoldLevel(lineNum) & stc.STC_FOLDLEVELHEADERFLAG:
				expanding = not self.GetFoldExpanded(lineNum)
				break

		lineNum = 0

		while lineNum < lineCount:
			level = self.GetFoldLevel(lineNum)
			if (
				level & stc.STC_FOLDLEVELHEADERFLAG
				and (level & stc.STC_FOLDLEVELNUMBERMASK) == stc.STC_FOLDLEVELBASE
			):
				if expanding:
					self.SetFoldExpanded(lineNum, True)
					lineNum = self.Expand(lineNum, True)
					lineNum -= 1
				else:
					lastChild = self.GetLastChild(lineNum, -1)
					self.SetFoldExpanded(lineNum, False)

					if lastChild > lineNum:
						self.HideLines(lineNum + 1, lastChild)

			lineNum += 1

	def Paste(self):
		# 		success = False
		# do = wx.TextDataObject()
		# 		if wx.TheClipboard.Open():
		# 		    success = wx.TheClipboard.GetData(do)
		# 		    wx.TheClipboard.Close()

		# 		if success:
		# 		    if not self.execplugin('on_paste', self, do.GetText()):
		# 		        wx.stc.StyledTextCtrl.Paste(self)
		wx.stc.StyledTextCtrl.Paste(self)

	def Copy(self):
		wx.stc.StyledTextCtrl.Copy(self)

	### NOTE: PythonSTC :: Expand 				=> Expand selected line
	def Expand(self, line, doExpand, force=False, visLevels=0, level=-1):
		lastChild = self.GetLastChild(line, level)
		line += 1

		while line <= lastChild:
			if force:
				if visLevels > 0:
					self.ShowLines(line, line)
				else:
					self.HideLines(line, line)
			else:
				if doExpand:
					self.ShowLines(line, line)

			if level == -1:
				level = self.GetFoldLevel(line)

			if level & stc.STC_FOLDLEVELHEADERFLAG:
				if force:
					if visLevels > 1:
						self.SetFoldExpanded(line, True)
					else:
						self.SetFoldExpanded(line, False)

					line = self.Expand(line, doExpand, force, visLevels - 1)

				else:
					if doExpand and self.GetFoldExpanded(line):
						line = self.Expand(line, True, force, visLevels - 1)
					else:
						line = self.Expand(line, False, force, visLevels - 1)
			else:
				line += 1

		return line


###-----------------------------------------------------------------------------
### NOTE: CodeEditor << PythonSTC :: todo
class CodeEditor(PythonSTC):
	#### NOTE: CodeEditor :: constructor 		=> __init__(self, parent)
	def __init__(self, parent):
		"""Constructor"""
		PythonSTC.__init__(self, parent, wx.NewIdRef(), style=wx.BORDER_NONE)
		self.SetUpEditor()
		self.last_name_saved = ""

	# NOTE: CodeEditor :: __str__		=> String representation of the class
	@classmethod
	def __str__(cls):
		attrs = [("last_name_saved", "str")]
		class_name = "CodeEditor"
		parent = "PythonSTC"
		methods = [
			("__init__", "self, parent"),
			("GetFilename", "self"),
			("SetFilename", "self, filename"),
			("GetValue", "self"),
			("SetValue", "self, value"),
			("IsModified", "self"),
			("Clear", "self"),
			("SetInsertionPoint", "self, pos"),
			("ShowPosition", "self, pos"),
			("GetLastPosition", "self"),
			("GetPositionFromLine", "self, line"),
			("GetRange", "self, start, end"),
			("GetSelection", "self"),
			("SetSelection", "self, start, end"),
			("SelectLine", "self, line"),
			("SetUpEditor", "self"),
			("RegisterModifiedEvent", "self, eventHandler"),
		]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)

	### NOTE: CodeEditor :: GetFilename 		=> Get the last name saved
	def GetFilename(self):
		return self.last_name_saved

	### NOTE: CodeEditor :: SetFilename 		=> Set the last name saved
	def SetFilename(self, filename):
		self.last_name_saved = filename

	### NOTE: CodeEditor :: SetValue 			=> Set the text to print in the editor
	### Some methods to make it compatible with how the wxTextCtrl is used
	def SetValue(self, value):
		self.SetText(value)
		self.EmptyUndoBuffer()
		self.SetSavePoint()

	### NOTE: CodeEditor :: GetValue 			=> Get the text printed in the editor
	def GetValue(self):
		return self.GetText()

	### NOTE: CodeEditor :: IsModified 		=> Flag to determine if the text is modified or not
	def IsModified(self):
		return self.GetModify()

	### NOTE: CodeEditor :: Clear 				=> Clear the text
	def Clear(self):
		self.ClearAll()

	### NOTE: CodeEditor :: SetInsertionPoint	=> Set an anchor for insertion
	def SetInsertionPoint(self, pos):
		self.SetCurrentPos(pos)
		self.SetAnchor(pos)

	### NOTE: CodeEditor :: ShowPosition 		=> Go to the line of selected position
	def ShowPosition(self, pos):
		line = self.LineFromPosition(pos)
		# 		self.EnsureVisible(line)
		self.GotoLine(line)

	### NOTE: CodeEditor :: GetLastPosition 	=> todo
	def GetLastPosition(self):
		return self.GetLength()

	### NOTE: CodeEditor :: GetPositionFromLine => todo
	def GetPositionFromLine(self, line):
		return self.PositionFromLine(line)

	### NOTE: CodeEditor :: GetRange 			=> Get the text range
	def GetRange(self, start, end):
		return self.GetTextRange(start, end)

	### NOTE: CodeEditor :: GetSelection 		=> Get the selected text
	def GetSelection(self):
		return self.GetAnchor(), self.GetCurrentPos()

	### NOTE: CodeEditor :: SetSelection 		=> Set the selected text
	def SetSelection(self, start, end):
		self.SetSelectionStart(start)
		self.SetSelectionEnd(end)

	### NOTE: CodeEditor :: SelectLine 		=> Select the line
	def SelectLine(self, line):
		start = self.PositionFromLine(line)
		end = self.GetLineEndPosition(line)
		self.SetSelection(start, end)

	### NOTE: CodeEditor :: SetUpEditor 		=> Configure lexer and color
	def SetUpEditor(self):
		"""
		This method carries out the work of setting up the demo editor.
		It's seperate so as not to clutter up the init code.
		"""
		import keyword

		self.SetLexer(stc.STC_LEX_PYTHON)
		self.SetKeyWords(0, " ".join(keyword.kwlist))

		### Enable folding
		self.SetProperty("fold", "1")

		### Highlight tab/space mixing (shouldn't be any)
		self.SetProperty("tab.timmy.whinge.level", "1")

		### Set left and right margins
		self.SetMargins(2, 2)

		### Set up the numbers in the margin for margin #1
		self.SetMarginType(1, wx.stc.STC_MARGIN_NUMBER)
		### Reasonable value for, say, 4-5 digits using a mono font (40 pix)
		self.SetMarginWidth(1, 40)

		### Indentation and tab stuff
		self.SetIndent(4)  # Proscribed indent size for wx
		self.SetIndentationGuides(True)  # Show indent guides
		self.SetBackSpaceUnIndents(True)  # Backspace unindents rather than delete 1 space
		self.SetTabIndents(True)  # Tab key indents
		self.SetTabWidth(4)  # Proscribed tab size for wx
		self.SetUseTabs(True)  # Use spaces rather than tabs, or
		# TabTimmy will complain!
		### White space
		self.SetViewWhiteSpace(False)  # Don't view white space

		### EOL: Since we are loading/saving ourselves, and the
		### strings will always have \n's in them, set the STC to
		### edit them that way.
		self.SetEOLMode(wx.stc.STC_EOL_LF)
		self.SetViewEOL(False)

		### No right-edge mode indicator
		self.SetEdgeMode(stc.STC_EDGE_NONE)

		### Setup a margin to hold fold markers
		self.SetMarginType(2, stc.STC_MARGIN_SYMBOL)
		self.SetMarginMask(2, stc.STC_MASK_FOLDERS)
		self.SetMarginSensitive(2, True)
		self.SetMarginWidth(2, 12)

		### and now set up the fold markers
		self.MarkerDefine(
			stc.STC_MARKNUM_FOLDEREND, stc.STC_MARK_BOXPLUSCONNECTED, "white", "black"
		)
		self.MarkerDefine(
			stc.STC_MARKNUM_FOLDEROPENMID, stc.STC_MARK_BOXMINUSCONNECTED, "white", "black"
		)
		self.MarkerDefine(stc.STC_MARKNUM_FOLDERMIDTAIL, stc.STC_MARK_TCORNER, "white", "black")
		self.MarkerDefine(stc.STC_MARKNUM_FOLDERTAIL, stc.STC_MARK_LCORNER, "white", "black")
		self.MarkerDefine(stc.STC_MARKNUM_FOLDERSUB, stc.STC_MARK_VLINE, "white", "black")
		self.MarkerDefine(stc.STC_MARKNUM_FOLDER, stc.STC_MARK_BOXPLUS, "white", "black")
		self.MarkerDefine(stc.STC_MARKNUM_FOLDEROPEN, stc.STC_MARK_BOXMINUS, "white", "black")

		### Global default style
		if wx.Platform == "__WXMSW__":
			self.StyleSetSpec(
				stc.STC_STYLE_DEFAULT, "fore:#000000,back:#FFFFFF,face:Courier New,size:9"
			)
		elif wx.Platform == "__WXMAC__":
			### TODO: if this looks fine on Linux too, remove the Mac-specific case
			### and use this whenever OS != MSW.
			self.StyleSetSpec(stc.STC_STYLE_DEFAULT, "fore:#000000,back:#FFFFFF,face:Monaco")
		else:
			self.StyleSetSpec(
				stc.STC_STYLE_DEFAULT, "fore:#000000,back:#FFFFFF,face:Courier,size:9"
			)

		# Clear styles and revert to default.
		self.StyleClearAll()

		# Following style specs only indicate differences from default.
		# The rest remains unchanged.

		# Line numbers in margin
		self.StyleSetSpec(wx.stc.STC_STYLE_LINENUMBER, "fore:#000000,back:#99A9C2")
		# Highlighted brace
		self.StyleSetSpec(wx.stc.STC_STYLE_BRACELIGHT, "fore:#00009D,back:#FFFF00")
		# Unmatched brace
		self.StyleSetSpec(wx.stc.STC_STYLE_BRACEBAD, "fore:#00009D,back:#FF0000")
		# Indentation guide
		self.StyleSetSpec(wx.stc.STC_STYLE_INDENTGUIDE, "fore:#CDCDCD")

		# Python styles
		self.StyleSetSpec(wx.stc.STC_P_DEFAULT, "fore:#000000")
		# Comments
		self.StyleSetSpec(wx.stc.STC_P_COMMENTLINE, "fore:#008000,back:#F0FFF0")
		self.StyleSetSpec(wx.stc.STC_P_COMMENTBLOCK, "fore:#008000,back:#F0FFF0")
		# Numbers
		self.StyleSetSpec(wx.stc.STC_P_NUMBER, "fore:#008080")
		# Strings and characters
		self.StyleSetSpec(wx.stc.STC_P_STRING, "fore:#800080")
		self.StyleSetSpec(wx.stc.STC_P_CHARACTER, "fore:#800080")
		# Keywords
		self.StyleSetSpec(wx.stc.STC_P_WORD, "fore:#000080,bold")
		# Triple quotes
		self.StyleSetSpec(wx.stc.STC_P_TRIPLE, "fore:#800080,back:#FFFFEA")
		self.StyleSetSpec(wx.stc.STC_P_TRIPLEDOUBLE, "fore:#800080,back:#FFFFEA")
		# Class names
		self.StyleSetSpec(wx.stc.STC_P_CLASSNAME, "fore:#0000FF,bold")
		# Function names
		self.StyleSetSpec(wx.stc.STC_P_DEFNAME, "fore:#008080,bold")
		# Operators
		self.StyleSetSpec(wx.stc.STC_P_OPERATOR, "fore:#800000,bold")
		# Identifiers. I leave this as not bold because everything seems
		# to be an identifier if it doesn't match the above criterae
		self.StyleSetSpec(wx.stc.STC_P_IDENTIFIER, "fore:#000000")

		# Caret color
		self.SetCaretForeground("BLUE")
		# Selection background
		self.SetSelBackground(1, "#66CCFF")

		self.SetSelBackground(True, wx.SystemSettings_GetColour(wx.SYS_COLOUR_HIGHLIGHT))
		self.SetSelForeground(True, wx.SystemSettings_GetColour(wx.SYS_COLOUR_HIGHLIGHTTEXT))

	### NOTE: CodeEditor :: RegisterModifiedEvent => todo
	def RegisterModifiedEvent(self, eventHandler):
		"""Register a handler for the modified event.  This is called when the text is modified.  The handler should be a callable that takes one argument, the event.  The event will have a GetEventObject() method that returns the CodeEditor instance that was modified."""
		self.Bind(wx.stc.EVT_STC_CHANGE, eventHandler)


### EditionFile-----------------------------------------------------
### NOTE: EditionFile << CodeEditor :: Expect EditionFile objects to clearly separate file and notebook attributes
class EditionFile(CodeEditor):
	"""EditionFile class that allows overriding and adding methods."""

	# NOTE: EditionFile :: constructor 	=> __init__(self, parent, path, code)
	def __init__(self, parent, path, code):
		"""Constructor"""
		CodeEditor.__init__(self, parent)

		# variables
		self.modify = False
		self.error_flag = False
		self.SetFilename(path)
		self.SetValue(code)

	def MarkAsModified(self):
		"""Mark the page as modified, as if the user had edited it."""
		self.modify = True
		self.SetSavePoint()

	# NOTE: EditionFile :: __str__		=> String representation of the class
	@classmethod
	def __str__(cls):
		attrs = [("modify", "boolean"), ("error_flag", "boolean")]
		class_name = "EditionFile"
		parent = "CodeEditor"
		methods = [("__init__", "self, parent"), ("ContainError", "self")]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)

	# NOTE: EditionFile :: ContainError 		=> Getter of the error flag
	def ContainError(self):
		"""Error"""
		return self.error_flag


### ----------------------------------------------------------------


### EditionNotebook-------------------------------------------------
### NOTE: EditionNotebook << wx.Notebook :: Notebook for multiple file edition
class EditionNotebook(wx.Notebook):
	"""Editor Notebook Class"""

	### NOTE: EditionNotebook :: constructor 	=> __init__(self, *args, **kwargs)
	def __init__(self, *args, **kwargs):
		"""
		Notebook class that allows overriding and adding methods.

		@param parent: parent windows
		@param id: id
		@param pos: windows position
		@param size: windows size
		@param style: windows style
		@param name: windows name
		"""

		wx.Notebook.__init__(self, *args, **kwargs)

		# local copy
		self.parent = args[0]
		self.pages = []  # keeps track of pages

		# variables
		self.force_saving = False

		# icon under tab
		imgList = wx.ImageList(16, 16)
		for img in ["code.png"]:
			imgList.Add(load_and_resize_image(img))
		self.AssignImageList(imgList)

		### binding
		self.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.__PageChanged)

		self.Show()

	def MarkCurrentPageAsModified(self):
		"""Mark the current editor page as modified."""
		page = self.GetCurrentPage()

		if page is None:
			return

		page.MarkAsModified()

		if hasattr(self.parent, "toolbar"):
			self.parent.toolbar.EnableTool(
				self.parent.save.GetId(),
				True,
			)

		self.parent.Notification(
			True,
			_(f"{os.path.basename(page.GetFilename())} modified"),  # noqa: INT001
			"",
			"",
		)

	# NOTE: EditionNotebook :: __str__		=> String representation of the class
	@classmethod
	def __str__(cls):
		attrs = [
			("parent", "UNDEFINED"),
			("pages", "list<EditionFile>"),
			("force_saving", "boolean"),
		]
		class_name = "EditionNotebook"
		parent = "wx.Notebook"
		methods = [
			("__init__", "self, parent, ID, pos, size, style"),
			("GetPages", "self"),
			("AddEditPage", "self, title, path"),
			("GetPageByName", "self, name"),
			("DoOpenFile", "self"),
			("DoSaveFile", "self, base_name, code"),
			("__PageChanged", "self, event"),
			("OnClosePage", "self, event"),
			("OnKeyDown", "self, event"),
			("OnCut", "self, event"),
			("OnCopy", "self, event"),
			("OnPaste", "self, event"),
			("OnReIndent", "self, event"),
			("OnDelete", "self, event"),
			("OnSelectAll", "self, event"),
			("<static> WriteFile", "fileName, code, encode"),
			("<static> CheckIndent", "filename"),
		]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)

	### NOTE: EditionNotebook :: GetPages 		=> Get the list of created pages
	def GetPages(self):
		"""Get the list of created pages"""
		return self.pages

	### NOTE: EditionNotebook :: AddEditPage 	=> Create a new page
	def AddEditPage(self, title="", path=""):
		"""
		Adds a new page for editing to the notebook and keeps track of it.

		@type title: string
		@param title: Title for a new page
		"""

		fileCode = ""

		### FIXME: try to consider zipfile in zipfile
		L = re.findall(rf"(.*\.(amd|cmd))\{os.sep}(.*)", path)

		if L:
			model_path, _, name = L.pop(0)
			if zipfile.is_zipfile(model_path):
				importer = zipfile.ZipFile(model_path, "r")
				fileInfo = importer.getinfo(name)
				fileCode = importer.read(fileInfo)
				importer.close()
		else:
			if os.path.exists(path):
				with open(path, "r") as f:
					fileCode = f.read()
			else:
				### fileCode is path (user work with IOString code, not file object)
				fileCode = path

		### new page
		newPage = EditionFile(self, path, fileCode)
		newPage.SetFocus()

		### bind the page
		newPage.Bind(wx.EVT_KEY_DOWN, self.OnKeyDown)
		newPage.Bind(wx.EVT_CHAR, self.parent.OnChar)
		newPage.Bind(wx.stc.EVT_STC_MODIFIED, self.OnPageTextModified)

		### add page
		self.pages.append(newPage)
		self.AddPage(newPage, title, imageId=0)

		### theme the new editor page when dark mode is enabled
		try:
			import Theme

			if Theme.IsDarkMode():
				Theme.ApplyToWindow(newPage)
		except Exception:  # noqa: S110
			pass

	### NOTE: EditionNotebook :: GetPageByName => Return the page with the required name
	def GetPageByName(self, name=""):
		"""Get the page with the required name"""
		for i in range(len(self.pages)):
			if name == self.GetPageText(i):
				return self.GetPage(i)
		return None

	### NOTE: EditionNotebook :: __PageChanged => Event when page changed
	def __PageChanged(self, evt):
		"""Page changed event handler.  This is called when the user changes pages in the notebook.  It updates the undo/redo buttons and deselects any selected text in the new page."""

		try:
			canvas = self.GetPage(self.GetSelection())

			### allows to activate redo and undo for each page
			self.parent.tb.EnableTool(wx.ID_UNDO, len(canvas.stockUndo) != 0)
			self.parent.tb.EnableTool(wx.ID_REDO, len(canvas.stockRedo) != 0)

			canvas.deselect()
			canvas.Refresh()

		except Exception:  # noqa: S110
			pass
		evt.Skip()

	### NOTE: EditionNotebook :: OnClosePage 	=> Event when the close button is clicked
	def OnClosePage(self, evt, id):
		"""Close current page.

		@type evt: event
		@param  evt: Event Object, None by default
		"""

		if self.GetPageCount() > 0:
			self.pages.remove(self.GetPage(id))
			return self.DeletePage(id)

		return True

	### NOTE: EditionNotebook :: OnKeyDown 	=> Event when key is pressed
	def OnKeyDown(self, event):
		"""On key down event handler.  This is called when the user presses a key in the editor.  It handles auto-completion and other key events."""
		keycode = event.GetKeyCode()
		controlDown = event.CmdDown()
		currentPage = self.GetCurrentPage()

		if keycode == wx.WXK_UP or keycode == wx.WXK_DOWN:
			event.Skip()
		elif keycode == 32 and controlDown:
			# pos = currentPage.GetCurrentPos()

			kw = keyword.kwlist[:]
			# kw.append("this_is_a_much_much_much_much_much_much_much_longer_value")

			kw.sort()  # Python sorts are case sensitive
			currentPage.AutoCompSetIgnoreCase(False)  # so this needs to match

			# Images are specified with a appended "?type"
			for i in range(len(kw)):
				if kw[i] in keyword.kwlist:
					kw[i] = kw[i] + "?1"

			currentPage.AutoCompShow(0, " ".join(kw))

		elif keycode == 68 and controlDown:
			cur_line = currentPage.GetCurrentLine()
			shiftDown = event.ShiftDown()
			if shiftDown:
				indent = currentPage.GetLineIndentPosition(cur_line)
				currentPage.Home()
				currentPage.DelWordRight()
				currentPage.SetCurrentPos(indent)
			else:
				currentPage.InsertText(currentPage.PositionFromLine(cur_line), "#")
		# elif keycode not in (32,13,9,8,27,316,314):
		# 	pos = currentPage.GetCurrentPos()
		# 	line = currentPage.GetLine(pos)
		# 	start = currentPage.WordStartPosition(pos, True)
		# 	end = currentPage.WordEndPosition(pos, True)
		# 	current_word = currentPage.GetTextRange(start, end)

		# 	kw = keyword.kwlist[:]
		# 	kw.append('self')

		# 	filtered_kw = [word for word in kw if word.startswith(current_word)]

		# 	filtered_kw.sort()  # Python sorts are case sensitive

		# 	if filtered_kw:
		# 		currentPage.AutoCompSetIgnoreCase(False)  # so this needs to match
		# 		currentPage.AutoCompShow(0, " ".join(filtered_kw))
		# 	else:
		# 		# If no suggestions are available, hide the autocomplete list
		# 		currentPage.AutoCompCancel()
		# 	event.Skip()
		else:
			event.Skip()

	### NOTE: EditionNotebook :: DoOpenFile 	=> Opening file method
	def DoOpenFile(self):
		"""Open a file and load its content into the current page of the notebook."""
		currentPage = self.GetCurrentPage()
		wcd = "All files (*)|*|Editor files (*.py)|*.py"
		dir = DEVSIMPY_PACKAGE_PATH  # type: ignore  # noqa: F821
		open_dlg = wx.FileDialog(
			self,
			message=_("Choose a file"),
			defaultDir=dir,
			defaultFile="",
			wildcard=wcd,
			style=wx.OPEN | wx.CHANGE_DIR,
		)
		if open_dlg.ShowModal() == wx.ID_OK:
			path = open_dlg.GetPath()

			try:
				with codecs.open(path, "r", "utf-8") as f:
					text = f.read()

				if currentPage.GetLastPosition():
					currentPage().Clear()
				currentPage().WriteText(text)
				currentPage().SetFilename(path)

				currentPage.modify = False

			except Exception as info:  
				wx.MessageBox(
					_("Error opening file:\n%s\n") % str(info),
					"Open file function",
					wx.OK | wx.ICON_ERROR,
				)

		open_dlg.Destroy()

	### NOTE: EditionNotebook :: DoSaveFile 	=> Saving file method
	def DoSaveFile(self, code):
		"""Save the current page of the notebook to a file.  If the file is in a zip archive, it will update the archive instead of saving to disk.  If the file is not in a zip archive, it will save to disk.  The code parameter is the text to save."""

		currentPage = self.GetCurrentPage()

		abs_path = currentPage.GetFilename()  # /home/../toto.*
		fic_filename = os.path.basename(abs_path)  # fileName toto.*
		model_dir = os.path.dirname(abs_path)  # model toto.amd

		### if zipfile
		if zipfile.is_zipfile(model_dir):
			model_name, _ext = os.path.basename(model_dir).split(".")  # toto, .amd or .cmd
			fic_name, fic_ext = fic_filename.split(".")  # toto, *

			### write code in base_name temporary file
			self.WriteFile(fic_filename, code)

			### update archive
			zf = ZipManager.Zip(model_dir)
			zf.Update(replace_files=[fic_filename])

			### Clean up the temporary file yourself
			try:
				os.remove(fic_filename)
			except Exception as info:  
				sys.exc_info()
				sys.stderr.write(_(f"File has not been deleted: {info}"))  # noqa: INT001

			### reload module only if zipped python file is not plugins
			### update only for python file of model which have path like .../name.amd(.cmd)/name.ext
			if isinstance(self.parent, Base) and fic_name == model_name and fic_ext == "py":
				self.parent.UpdateModule()

		### if python file in zipfile but also in directory into zipfile
		elif zipfile.is_zipfile(os.path.dirname(model_dir)):
			r_file = os.path.join(os.path.basename(model_dir), fic_filename)
			model_dir = os.path.dirname(model_dir)

			model_name, _ext = os.path.basename(model_dir).split(".")  # toto, .amd or .cmd
			fic_name, fic_ext = fic_filename.split(".")  # toto, *

			### write code in base_name temporary file
			self.WriteFile(fic_filename, code)

			### update archive
			zf = ZipManager.Zip(model_dir)

			zf.Update(replace_files=[r_file])

			# Clean up the temporary file yourself
			os.remove(fic_filename)

			### reload module only if zipped python file is not plugins
			### update only for python file of model which have path like .../name.amd(.cmd)/name.ext
			if isinstance(self.parent, Base) and fic_name == model_name and fic_ext == "py":
				self.parent.UpdateModule()

		### if python file not in zipfile
		else:
			# assert (os.path.isfile(abs_path))
			if os.path.isfile(abs_path):
				### write code in last name saved file
				self.WriteFile(abs_path, code)

				if isinstance(self.parent, Base):
					### reload module
					self.parent.UpdateModule()
			else:
				pass

		### disable save icon in toolbar
		self.parent.toolbar.EnableTool(self.parent.save.GetId(), False)

		### status bar notification
		self.parent.Notification(False, _("%s saved") % fic_filename.replace("*", ""), "", "")

	### NOTE: EditionNotebook :: @WriteFile 	=> Write with correct encode
	@staticmethod
	def WriteFile(fileName, code, encode="utf-8"):
		"""Static method which write modification to the fileName file"""

		with codecs.open(fileName, "w", encode) as f:
			f.write(code)

	### NOTE: EditionNotebook :: OnCut 		=> Event on cut
	def OnCut(self, event):
		"""Cut the text"""
		self.GetCurrentPage().Cut()

	### NOTE: EditionNotebook :: OnCopy 		=> Event on copy
	def OnCopy(self, event):
		"""Copy the text"""
		self.GetCurrentPage().Copy()

	### NOTE: EditionNotebook :: OnPaste 		=> Event on paste
	def OnPaste(self, event):
		"""Paste the text"""
		self.GetCurrentPage().Paste()

	### NOTE: EditionNotebook :: CheckIndent 	=> Check the code indentation
	@staticmethod
	@redirectStdout
	def CheckIndent(fileName):
		"""Check the code indentation of the fileName file"""
		### NOTE: tabnanny.check(fileName) => check the indentation of the fileName file

		### if fileName is a python file
		if os.path.isfile(fileName) and fileName.endswith(".py"):
			tabnanny.check(fileName)
		else:
			### if fileName is a zipfile
			zip_path = os.path.dirname(fileName)

			### if zipfile
			if zipfile.is_zipfile(zip_path):
				python_file = os.path.basename(fileName)

				with zipfile.ZipFile(zip_path, "r") as zip_ref:  # noqa: SIM117
					### Extraction
					with TemporaryDirectory() as temp_dir:
						extracted_path = zip_ref.extract(python_file, temp_dir)  # Extraction
						### Check indentation
						try:
							tabnanny.check(extracted_path)
						except Exception as e:  
							sys.stderr.write(_(f"Erreur dans {python_file} : {e}"))  # noqa: INT001

	### NOTE: EditionNotebook :: OnReIndent 	=> Event on re-indent
	def OnReIndent(self, event):
		"""Reindent all the text"""
		cp = self.GetCurrentPage()

		parent_path = os.path.dirname(cp.GetFilename())
		tempdir = os.path.realpath(gettempdir())

		### if zipfile
		if zipfile.is_zipfile(parent_path):
			### python name file
			name = os.path.basename(cp.GetFilename())

			### extract python file from zip in tmp directory
			sourceZip = zipfile.ZipFile(parent_path, "r")
			sourceZip.extract(name, tempdir)
			sourceZip.close()

			### temporary python name file
			python_file = os.path.join(tempdir, name)
		else:
			### python name file
			python_file = cp.GetFilename()

		### reindent from file
		os.system(
			"python {}".format(os.path.join(DEVSIMPY_PACKAGE_PATH, "reindent.py"))  # type: ignore  # noqa: F821
			+ " "
			+ python_file
		) 

		### only with python 2.6
		with codecs.open(str(python_file), "r", "utf-8") as f:
			text = f.read()

		### relaod text in the textCtrl of Editor
		cp.Clear()
		cp.SetValue(text)

		### status bar notification
		self.parent.Notification(
			True, _(f"{os.path.basename(cp.GetFilename())} re-indented"), "", ""  # noqa: INT001
		) 

	def OnCommentUnComment(self, event):
		"""Comment/Uncomment current line(s)"""
		cp = self.GetCurrentPage()
		selected_txt = cp.GetSelectedText()
		raws = selected_txt.split("\n")

		### select lines
		if len(raws) > 1:
			commented_txt = ""
			### for each raw, we insert # in front of the first caractere of the string in raw
			for i, raw in enumerate(raws):
				### find index position of the first caractere
				find = re.search(r"[A-Za-z#]", raw)
				### if caracter finded (False in the case of raw without caratere...)
				if find:
					### position of the first caractere in the raw
					pos = find.start()
					### \n not for the last line
					end_line = "\n" if i < len(raws) - 1 else ""
					### comment symbol in python
					symbol = "#"

					### uncomment - comment symbol is finded
					if raw[pos] == symbol:
						raw = raw.replace(symbol, "")
						symbol = ""

					commented_txt += "".join(f"{raw[:pos]}{symbol}{raw[pos:]}{end_line}")

			### replace slelected text by the commented text
			cp.ReplaceSelection(commented_txt)
		### cursor is in the line to comment/uncomment
		else:
			### comment symbol in python
			symbol = "#"

			### pointed line that contain the line to comment/unncomment
			pointed_txt, pos = cp.GetCurLine()
			cur_line = cp.GetCurrentLine()
			### search #
			find = re.search(r"[#]", pointed_txt)
			### uncomment - comment symbol is finded
			if find:
				### remove # and \n
				pointed_txt = pointed_txt.replace(symbol, "").replace("\n", "")
				pos_from = cp.PositionFromLine(cur_line)
				pos_to = pos_from + len(pointed_txt) + 1
				### replace the commented line by the uncommented one
				cp.Replace(pos_from, pos_to, pointed_txt)
			### comment
			else:
				cp.InsertText(cp.PositionFromLine(cur_line), symbol)

		### status bar notification
		self.parent.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	# def OnUnComment(self, event):
	# """ Uncomment current line(s)
	# """
	# cp = self.GetCurrentPage()
	# cur_line = cp.GetCurrentLine()
	# indent = cp.GetLineIndentPosition(cur_line)
	# cp.Home()
	# cp.DelWordRight()
	# cp.SetCurrentPos(indent)

	###
	def OnDelete(self, event):
		"""Delete selected text"""
		cp = self.GetCurrentPage()
		frm, to = cp.GetSelection()
		cp.Remove(frm, to)

	###
	def OnSelectAll(self, event):
		"""Select all the text"""
		self.GetCurrentPage().SelectAll()

	###
	def OnPageTextModified(self, event):
		"""Invalidate the Experimental Frame result when the model code changes."""
		try:
			mod_type = event.GetModificationType()
			if mod_type & (wx.stc.STC_MOD_INSERTTEXT | wx.stc.STC_MOD_DELETETEXT):
				host = getattr(self, "parent", None)
				panel = getattr(host, "experimental_frame_panel", None)
				if panel is not None:
					panel.notify_editor_modified(event.GetEventObject())
		except Exception:  # noqa: S110
			pass

		event.Skip()


def _same_editor_path(first, second):
	"""Return True when two model paths refer to the same file."""
	first = str(first or "")
	second = str(second or "")
	if not first or not second:
		return False
	first_path = os.path.normcase(os.path.normpath(first.replace("/", os.sep)))
	second_path = os.path.normcase(os.path.normpath(second.replace("/", os.sep)))
	return first_path == second_path


def _editor_port_count(value):
	"""Return a non-negative port count."""
	try:
		return max(0, int(value))
	except (TypeError, ValueError):
		return 0


EXPERIMENTAL_FRAME_COMPONENT_NAMES = ("Generator", "Acceptor", "Transducer")


def _editor_default_ef_components():
	"""Return the deterministic Experimental Frame component code."""
	import AtomicModelValidator as validator

	return validator.deterministic_experimental_frame_components()


def _editor_experimental_frame_error(components):
	"""Return a readable error when ``components`` contains invalid Python."""
	if not isinstance(components, dict):
		return "The Experimental Frame component code is missing."

	for name in EXPERIMENTAL_FRAME_COMPONENT_NAMES:
		code = components.get(name)
		if not isinstance(code, str) or not code.strip():
			return f"The Experimental Frame {name} code is missing."
		try:
			compile(code, f"{name}.py", "exec")
		except SyntaxError as error:
			return (
				f"Invalid Experimental Frame {name} code at line "
				f"{error.lineno}: {error.msg}"
			)

	return ""


def _editor_model_archive_path(block, python_path=""):
	"""Return the ``.amd`` archive containing the model of a code block."""
	parent = os.path.dirname(str(python_path or ""))
	if parent and parent.lower().endswith(".amd") and zipfile.is_zipfile(parent):
		return parent

	model_path = str(getattr(block, "model_path", "") or "")
	if model_path.lower().endswith(".amd") and zipfile.is_zipfile(model_path):
		return model_path

	return ""


def _run_editor_experimental_frame(
	snapshot,
	stop_event=None,
	store_ef=False,
	duration=None,
	timeout=None,
	progress=None,
	ef_components=None,
	used_ai=None,
):
	"""Simulate an editor snapshot inside its Experimental Frame.

	The current editor code is written to a temporary Python file so that
	unsaved changes are used. The function has no wxPython dependency so it can
	run in a background thread.
	"""
	import hashlib
	import shutil
	import tempfile
	import time

	import AtomicModelValidator as validator

	model_info = dict((snapshot or {}).get("model_info") or {})
	source = str((snapshot or {}).get("source") or "")
	archive = str((snapshot or {}).get("archive") or "")
	label = str(model_info.get("label") or "")

	if not source.strip():
		message = _("The atomic model has no source code to simulate.")
		return {
			"label": label,
			"python_path": str(model_info.get("python_path") or ""),
			"success": False,
			"status": "failed",
			"error": message,
			"log": message,
			"warnings": [],
			"cache": "off",
			"used_ai": False,
			"structure": None,
			"trace": {},
			"trace_text": "",
			"duration": float(duration or getattr(validator, "DEFAULT_DURATION", 10.0)),
			"archive": archive,
			"elapsed": 0.0,
		}

	class_name = validator.model_class_from_source(
		source, fallback=label or "AtomicModel"
	)
	model_info["class_name"] = class_name
	source_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()
	archive_source_sha256 = ""
	archive_source_matches_editor = False

	if archive and model_info.get("python_path"):
		try:
			archive_source_bytes = validator.model_python_source(
				model_info["python_path"]
			)
			archive_source_sha256 = hashlib.sha256(archive_source_bytes).hexdigest()
			archive_source_matches_editor = (
				archive_source_sha256 == source_sha256
				or archive_source_bytes.replace(b"\r\n", b"\n")
				== source.encode("utf-8").replace(b"\r\n", b"\n")
			)
		except Exception:
			archive_source_sha256 = ""
			archive_source_matches_editor = False
	work_directory = tempfile.mkdtemp(prefix="devsimpy_editor_ef_")

	try:
		file_name = f"{class_name}.py" if class_name.isidentifier() else "AtomicModel.py"
		python_path = os.path.join(work_directory, file_name)

		with open(python_path, "w", encoding="utf-8", newline="\n") as stream:
			stream.write(source)

		metadata = None
		try:
			metadata = validator.cached_experimental_frame(model_info)
		except Exception:
			metadata = None

		metadata_matches = bool(
			metadata and metadata.get("source_sha256") == source_sha256
		)
		defaults = validator.deterministic_experimental_frame_components()
		provided_components = (
			dict(ef_components) if isinstance(ef_components, dict) and ef_components else None
		)

		if provided_components is not None:
			components = provided_components
			component_error = _editor_experimental_frame_error(components)
			if component_error:
				return {
					"label": label,
					"python_path": str(model_info.get("python_path") or ""),
					"success": False,
					"status": "failed",
					"error": component_error,
					"log": component_error,
					"warnings": [],
					"cache": "off",
					"used_ai": bool(used_ai),
					"structure": None,
					"trace": {},
					"trace_text": "",
					"duration": float(
						duration or getattr(validator, "DEFAULT_DURATION", 10.0)
					),
					"archive": archive,
					"elapsed": 0.0,
				}
			if (
				metadata_matches
				and metadata.get("ef_components") == components
			):
				cache_status = "hit"
				used_ai_value = bool(metadata.get("used_ai"))
			elif components == defaults:
				cache_status = "generated"
				used_ai_value = bool(used_ai)
			else:
				cache_status = "edited"
				used_ai_value = bool(used_ai)
		elif metadata_matches:
			components = metadata.get("ef_components")
			component_error = _editor_experimental_frame_error(components)
			if component_error:
				components = defaults
				cache_status = "generated"
				used_ai_value = False
			else:
				cache_status = "hit"
				used_ai_value = bool(metadata.get("used_ai"))
		else:
			components = defaults
			cache_status = "generated"
			used_ai_value = False

		if (
			not isinstance(components, dict)
			or not validator.experimental_frame_components_valid(components)
		):
			components = defaults
			cache_status = "generated"
			used_ai_value = False

		components = dict(components)

		run_info = dict(model_info)
		run_info["python_path"] = python_path
		### Keep the archive out of the worker cache lookup: the temporary
		### file holds the current editor code and metadata is stored below.
		run_info["archive"] = ""

		duration_value = float(
			duration or getattr(validator, "DEFAULT_DURATION", 10.0) or 10.0
		)
		timeout_value = float(
			timeout or getattr(validator, "DEFAULT_TIMEOUT", 120.0) or 120.0
		)

		results = validator.run_deep_checks(
			[run_info],
			duration=duration_value,
			timeout=timeout_value,
			store_ef=False,
			max_workers=1,
			kernel=None,
			strategy=None,
			progress=progress,
			use_ai=False,
			stop_event=stop_event,
			ef_components=components,
			used_ai=used_ai_value,
		)
		result = (
			dict(results[0])
			if results
			else {
				"label": label,
				"python_path": python_path,
				"success": False,
				"status": "failed",
				"error": _("No simulation result was returned."),
				"log": "",
				"warnings": [],
				"cache": cache_status,
				"used_ai": used_ai_value,
				"structure": None,
				"trace": {},
				"trace_text": "",
				"duration": duration_value,
				"archive": archive,
				"elapsed": 0.0,
			}
		)

		result["cache"] = cache_status
		result["archive"] = archive
		result["editor_source_sha256"] = source_sha256

		if result.get("success") and store_ef and archive:
			log_text = str(result.get("log") or "")
			if archive_source_matches_editor and archive_source_sha256:
				payload = validator.build_experimental_frame_metadata(
					model_info,
					components,
					used_ai=used_ai_value,
					duration=duration_value,
					source_sha256=archive_source_sha256,
				)
				payload["created_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

				if validator.write_experimental_frame_metadata(archive, payload):
					message = _("Experimental Frame stored in %s.") % archive
				else:
					message = _("Could not store the Experimental Frame in '%s'.") % archive
					warnings = list(result.get("warnings") or [])
					warnings.append(message)
					result["warnings"] = warnings
				result["log"] = f"{log_text}\n{message}" if log_text else message
			else:
				message = _(
					"Experimental Frame not stored: save the model in '%s' "
					"before storing its Experimental Frame."
				) % archive
				warnings = list(result.get("warnings") or [])
				warnings.append(message)
				result["warnings"] = warnings
				result["log"] = f"{log_text}\n{message}" if log_text else message

		return result
	except Exception as error:
		return {
			"label": label,
			"python_path": str(model_info.get("python_path") or ""),
			"success": False,
			"status": "failed",
			"error": f"{type(error).__name__}: {error}",
			"log": traceback.format_exc(),
			"warnings": [],
			"cache": "off",
			"used_ai": False,
			"structure": None,
			"trace": {},
			"trace_text": "",
			"duration": float(duration or getattr(validator, "DEFAULT_DURATION", 10.0)),
			"archive": archive,
			"elapsed": 0.0,
		}
	finally:
		shutil.rmtree(work_directory, ignore_errors=True)


class ExperimentalFramePanel(wx.Panel):
	"""Bottom-docked Experimental Frame preview and simulation panel."""

	def __init__(self, parent, editor_host=None):
		super().__init__(parent)
		self.editor_host = editor_host
		self._busy = False
		self._stop_event = None
		self._stale = False
		self._result = None
		self._snapshot = None
		self._last_source_sha256 = ""
		self._current_structure = None
		self._ef_components_override = None
		self._ef_components_loaded = None
		self._ef_components_used_ai = False
		self._ef_code_component = EXPERIMENTAL_FRAME_COMPONENT_NAMES[0]
		self._ef_code_drafts = {}
		self._ef_model_key = None
		self.SetMinSize((-1, 140))

		main_sizer = wx.BoxSizer(wx.VERTICAL)
		header = wx.BoxSizer(wx.HORIZONTAL)

		self.title_label = wx.StaticText(self, label=_("Experimental Frame"))
		title_font = self.title_label.GetFont()
		title_font.SetWeight(wx.FONTWEIGHT_BOLD)
		self.title_label.SetFont(title_font)
		header.Add(self.title_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)

		self.status_label = wx.StaticText(
			self,
			label=_("No Experimental Frame simulation yet."),
		)
		header.Add(self.status_label, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)

		self.store_ef_checkbox = wx.CheckBox(self, label=_("Store in .amd"))
		self.store_ef_checkbox.SetToolTip(
			_("Store the validated Experimental Frame in the model archive")
		)
		self.store_ef_checkbox.SetValue(True)
		self.store_ef_checkbox.Disable()
		header.Add(
			self.store_ef_checkbox,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			8,
		)

		self.progress_indicator = wx.ActivityIndicator(
			self,
			wx.NewIdRef(),
			size=(20, 20),
		)
		self.progress_indicator.Hide()
		header.Add(
			self.progress_indicator,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			4,
		)

		self.run_button = wx.Button(self, label=_("Run Experimental Frame"))
		self.run_button.Bind(wx.EVT_BUTTON, self._on_run)
		header.Add(self.run_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)

		self.stop_button = wx.Button(self, label=_("Stop"))
		self.stop_button.Bind(wx.EVT_BUTTON, self._on_stop)
		self.stop_button.Disable()
		header.Add(self.stop_button, 0, wx.ALIGN_CENTER_VERTICAL)

		content_sizer = wx.BoxSizer(wx.HORIZONTAL)

		preview_box = wx.BoxSizer(wx.VERTICAL)
		preview_box.Add(
			wx.StaticText(self, label=_("Experimental Frame structure")),
			0,
			wx.BOTTOM,
			2,
		)
		self.preview_panel = None
		try:
			from CoupledStructurePreview import StructurePreviewPanel

			self.preview_panel = StructurePreviewPanel(self)
			self.preview_panel.SetMessage(
				_(
					"Run the Experimental Frame to display the frame and its "
					"simulation result."
				)
			)
			preview_box.Add(self.preview_panel, 1, wx.EXPAND)
		except Exception as error:
			preview_box.Add(
				wx.StaticText(
					self,
					label=_("Experimental Frame preview unavailable: %s") % error,
				),
				1,
				wx.EXPAND,
			)

		output_box = wx.BoxSizer(wx.VERTICAL)
		self.output_notebook = wx.Notebook(self)

		result_page = wx.Panel(self.output_notebook)
		result_sizer = wx.BoxSizer(wx.VERTICAL)
		self.log_ctrl = wx.TextCtrl(
			result_page,
			style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL,
		)
		self.log_ctrl.SetValue(_("No simulation result yet."))
		result_sizer.Add(self.log_ctrl, 1, wx.EXPAND)
		result_page.SetSizer(result_sizer)

		trace_page = wx.Panel(self.output_notebook)
		trace_sizer = wx.BoxSizer(wx.VERTICAL)
		self.trace_ctrl = wx.TextCtrl(
			trace_page,
			style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL,
		)
		self.trace_ctrl.SetValue(_("No simulation trace yet."))
		trace_sizer.Add(self.trace_ctrl, 1, wx.EXPAND)
		trace_page.SetSizer(trace_sizer)

		code_page = wx.Panel(self.output_notebook)
		code_sizer = wx.BoxSizer(wx.VERTICAL)
		code_header = wx.BoxSizer(wx.HORIZONTAL)
		code_header.Add(
			wx.StaticText(code_page, label=_("Experimental Frame model:")),
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			4,
		)
		self.ef_component_choice = wx.Choice(
			code_page,
			choices=list(EXPERIMENTAL_FRAME_COMPONENT_NAMES),
		)
		self.ef_component_choice.SetSelection(0)
		self.ef_component_choice.Bind(wx.EVT_CHOICE, self._on_ef_component_changed)
		code_header.Add(
			self.ef_component_choice,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			8,
		)
		self.apply_ef_code_button = wx.Button(code_page, label=_("Apply code"))
		self.apply_ef_code_button.Bind(wx.EVT_BUTTON, self._on_apply_ef_code)
		code_header.Add(
			self.apply_ef_code_button,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			4,
		)
		self.reset_ef_code_button = wx.Button(code_page, label=_("Reset to default"))
		self.reset_ef_code_button.Bind(wx.EVT_BUTTON, self._on_reset_ef_code)
		code_header.Add(
			self.reset_ef_code_button,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			8,
		)
		self.ef_code_status_label = wx.StaticText(code_page, label="")
		code_header.Add(self.ef_code_status_label, 1, wx.ALIGN_CENTER_VERTICAL)
		code_sizer.Add(
			code_header,
			0,
			wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP,
			4,
		)
		self.ef_code_editor = None
		try:
			self.ef_code_editor = CodeEditor(code_page)
			code_sizer.Add(self.ef_code_editor, 1, wx.EXPAND | wx.ALL, 4)
		except Exception as error:
			code_sizer.Add(
				wx.StaticText(
					code_page,
					label=_("Experimental Frame code editor unavailable: %s") % error,
				),
				1,
				wx.EXPAND | wx.ALL,
				4,
			)
		code_page.SetSizer(code_sizer)

		self.output_notebook.AddPage(result_page, _("Simulation result"))
		self.output_notebook.AddPage(trace_page, _("Simulation trace"))
		self.output_notebook.AddPage(code_page, _("Experimental Frame code"))
		output_box.Add(self.output_notebook, 1, wx.EXPAND)

		content_sizer.Add(preview_box, 3, wx.EXPAND | wx.RIGHT, 6)
		content_sizer.Add(output_box, 2, wx.EXPAND)

		main_sizer.Add(header, 0, wx.EXPAND | wx.ALL, 4)
		main_sizer.Add(
			content_sizer,
			1,
			wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM,
			4,
		)
		self.SetSizer(main_sizer)

		defaults = self._default_ef_components()
		if defaults and self.ef_code_editor is not None:
			self._ef_components_loaded = dict(defaults)
			self.ef_code_editor.SetValue(
				str(defaults.get(self._ef_code_component, ""))
			)

	def _RunOnUi(self, callback, *args):
		"""Run ``callback`` on the GUI thread."""
		if threading.current_thread() is threading.main_thread():
			callback(*args)
		else:
			wx.CallAfter(callback, *args)

	def _model_block(self):
		return getattr(self.editor_host, "cb", None)

	def _model_page(self):
		nb = getattr(self.editor_host, "nb", None)
		if nb is None:
			return None

		block = self._model_block()
		model_path = str(getattr(block, "python_path", "") or "")

		if model_path:
			for index in range(nb.GetPageCount()):
				page = nb.GetPage(index)
				if not isinstance(page, EditionFile):
					continue
				if _same_editor_path(page.GetFilename(), model_path):
					return page
			return None

		current = nb.GetCurrentPage()
		if isinstance(current, EditionFile):
			return current
		return None

	def is_model_page(self, page):
		"""Return True when ``page`` is the atomic model source page."""
		if not isinstance(page, EditionFile):
			return False
		block = self._model_block()
		model_path = str(getattr(block, "python_path", "") or "")
		if not model_path:
			return True
		return _same_editor_path(page.GetFilename(), model_path)

	def _model_snapshot(self):
		import hashlib

		import AtomicModelValidator as validator

		block = self._model_block()
		if block is None:
			return None

		page = self._model_page()
		python_path = str(getattr(block, "python_path", "") or "")
		if not python_path and page is not None:
			python_path = str(page.GetFilename() or "")
		if not python_path:
			return None

		source = ""
		if page is not None:
			source = page.GetValue()
		else:
			try:
				source = validator.model_python_source(python_path).decode(
					"utf-8", errors="replace"
				)
			except Exception:
				source = ""

		label = str(getattr(block, "label", "") or "")
		if not label:
			label = os.path.splitext(os.path.basename(python_path))[0]
		raw_args = getattr(block, "args", None)
		archive = _editor_model_archive_path(block, python_path)
		model_info = {
			"label": label,
			"python_path": python_path,
			"archive": archive,
			"inputs": _editor_port_count(getattr(block, "input", 0)),
			"outputs": _editor_port_count(getattr(block, "output", 0)),
			"args": dict(raw_args) if isinstance(raw_args, dict) else {},
		}

		if source.strip():
			class_name = validator.model_class_from_source(
				source, fallback=label or "AtomicModel"
			)
		else:
			class_name = validator.model_class_name(
				python_path, fallback=label or "AtomicModel"
			)
		if class_name:
			model_info["class_name"] = class_name

		source_sha256 = (
			hashlib.sha256(source.encode("utf-8")).hexdigest() if source else ""
		)
		return {
			"model_info": model_info,
			"source": source,
			"source_sha256": source_sha256,
			"archive": archive,
		}

	def _preview_components(self, model_info, source_sha256):
		import AtomicModelValidator as validator

		metadata = None
		try:
			metadata = validator.cached_experimental_frame(model_info)
		except Exception:
			metadata = None

		if (
			metadata
			and metadata.get("source_sha256") == source_sha256
			and validator.experimental_frame_components_valid(
				metadata.get("ef_components")
			)
		):
			return dict(metadata["ef_components"]), bool(metadata.get("used_ai"))

		return validator.deterministic_experimental_frame_components(), False

	def _default_ef_components(self):
		try:
			return dict(_editor_default_ef_components())
		except Exception:
			return {}

	def _snapshot_model_key(self, snapshot):
		if not isinstance(snapshot, dict):
			return None
		model_info = snapshot.get("model_info") or {}
		label = str(model_info.get("label") or "")
		python_path = str(model_info.get("python_path") or "")
		if python_path:
			python_path = os.path.normcase(
				os.path.normpath(python_path.replace("/", os.sep))
			)
		return (label, python_path)

	def _adopt_model_snapshot(self, snapshot):
		key = self._snapshot_model_key(snapshot)
		if key is None:
			return
		if self._ef_model_key is not None and key != self._ef_model_key:
			self._ef_components_override = None
			self._ef_components_loaded = None
			self._ef_components_used_ai = False
			self._ef_code_drafts = {}
		self._ef_model_key = key

	def _active_ef_components(self, snapshot=None):
		import AtomicModelValidator as validator

		snapshot = snapshot or self._model_snapshot() or self._snapshot
		self._adopt_model_snapshot(snapshot)

		if isinstance(self._ef_components_override, dict) and (
			validator.experimental_frame_components_valid(
				self._ef_components_override
			)
		):
			return dict(self._ef_components_override), bool(
				self._ef_components_used_ai
			)

		if snapshot is None:
			return self._default_ef_components(), False

		components, used_ai = self._preview_components(
			snapshot.get("model_info") or {},
			snapshot.get("source_sha256", ""),
		)
		if not validator.experimental_frame_components_valid(components):
			components = self._default_ef_components()
			used_ai = False
		self._ef_components_used_ai = bool(used_ai)
		return dict(components), bool(used_ai)

	def _selected_ef_component_name(self):
		choice = getattr(self, "ef_component_choice", None)
		if choice is not None:
			selected = choice.GetStringSelection()
			if selected in EXPERIMENTAL_FRAME_COMPONENT_NAMES:
				return selected
			index = choice.GetSelection()
			if 0 <= index < len(EXPERIMENTAL_FRAME_COMPONENT_NAMES):
				return EXPERIMENTAL_FRAME_COMPONENT_NAMES[index]
		return self._ef_code_component

	def _set_ef_code_status(self, message):
		try:
			if self and not self.IsBeingDeleted() and self.ef_code_status_label:
				self.ef_code_status_label.SetLabel(str(message or ""))
		except Exception:  # noqa: S110
			pass

	def _load_ef_code_component(self, name, components=None):
		components = (
			dict(components)
			if isinstance(components, dict)
			else dict(self._ef_components_loaded or {})
		)
		code = self._ef_code_drafts.get(name, components.get(name, ""))
		if self.ef_code_editor is not None:
			self.ef_code_editor.SetValue(str(code or ""))

	def _sync_ef_code_editor(self, components, force=False):
		components = dict(components or {})
		changed = force or self._ef_components_loaded != components
		self._ef_components_loaded = dict(components)
		if changed:
			self._ef_code_drafts = {}
			name = self._selected_ef_component_name()
			self._ef_code_component = name
			self._load_ef_code_component(name, components)

	def _rebuild_preview_for_components(self, components):
		import AtomicModelValidator as validator

		snapshot = self._model_snapshot() or self._snapshot
		self._snapshot = snapshot
		if snapshot is None:
			return False
		try:
			structure = validator.build_experimental_frame_structure(
				snapshot.get("model_info") or {}, components
			)
		except Exception as error:
			message = _("Unable to build the Experimental Frame: %s") % error
			if self.preview_panel is not None:
				self.preview_panel.SetMessage(message)
			self._set_status(message)
			return False
		self._current_structure = structure
		if self.preview_panel is not None:
			self.preview_panel.SetStructure(structure)
		return True

	def _on_ef_component_changed(self, event=None):
		previous = self._ef_code_component
		if self.ef_code_editor is not None:
			self._ef_code_drafts[previous] = self.ef_code_editor.GetValue()
		name = self._selected_ef_component_name()
		self._ef_code_component = name
		components = self._ef_components_loaded
		if not components:
			components, _used_ai = self._active_ef_components()
			self._ef_components_loaded = dict(components)
		self._load_ef_code_component(name, components)
		self._set_ef_code_status(_("Viewing %s code.") % name)
		if event is not None:
			event.Skip()

	def _on_apply_ef_code(self, event=None):
		name = self._selected_ef_component_name()
		if self.ef_code_editor is None:
			self._set_ef_code_status(
				_("The Experimental Frame code editor is unavailable.")
			)
			return False
		code = self.ef_code_editor.GetValue()
		if not str(code or "").strip():
			message = _("The Experimental Frame %s code is empty.") % name
			self._set_ef_code_status(message)
			self._set_status(message)
			return False
		try:
			compile(str(code), f"{name}.py", "exec")
		except SyntaxError as error:
			message = _(
				"Invalid Experimental Frame %s code at line %s: %s"
			) % (name, error.lineno, error.msg)
			self._set_ef_code_status(message)
			self._set_status(message)
			return False

		base_components, used_ai = self._active_ef_components()
		components = dict(base_components or self._default_ef_components())
		components[name] = str(code)
		error = _editor_experimental_frame_error(components)
		if error:
			self._set_ef_code_status(error)
			self._set_status(error)
			return False

		self._ef_components_override = dict(components)
		self._ef_components_used_ai = bool(used_ai)
		self._ef_components_loaded = dict(components)
		self._ef_code_drafts.pop(name, None)
		self._ef_code_component = name
		if not self._rebuild_preview_for_components(components):
			return False
		self._stale = True
		self._set_ef_code_status(_("Applied %s code.") % name)
		self._set_status(
			_(
				"Experimental Frame code updated. Run the Experimental Frame "
				"to simulate the current code."
			)
		)
		if event is not None:
			event.Skip()
		return True

	def _on_reset_ef_code(self, event=None):
		name = self._selected_ef_component_name()
		defaults = self._default_ef_components()
		if not defaults:
			self._set_ef_code_status(
				_("No default Experimental Frame code is available.")
			)
			return False
		base_components, used_ai = self._active_ef_components()
		components = dict(base_components or defaults)
		components[name] = defaults.get(name, "")
		error = _editor_experimental_frame_error(components)
		if error:
			self._set_ef_code_status(error)
			self._set_status(error)
			return False

		self._ef_components_override = dict(components)
		self._ef_components_used_ai = bool(used_ai)
		self._ef_components_loaded = dict(components)
		self._ef_code_drafts.pop(name, None)
		self._ef_code_component = name
		self._load_ef_code_component(name, components)
		if not self._rebuild_preview_for_components(components):
			return False
		self._stale = True
		self._set_ef_code_status(_("Reset %s code to default.") % name)
		self._set_status(
			_(
				"Experimental Frame code updated. Run the Experimental Frame "
				"to simulate the current code."
			)
		)
		if event is not None:
			event.Skip()
		return True

	def _set_status(self, message):
		try:
			if self and not self.IsBeingDeleted() and self.status_label:
				self.status_label.SetLabel(str(message or ""))
				self.status_label.SetToolTip(str(message or ""))
		except Exception:  # noqa: S110
			pass

	def RefreshPreview(self, snapshot=None):
		"""Display the Experimental Frame structure of the current model."""
		import AtomicModelValidator as validator

		snapshot = snapshot or self._model_snapshot()
		self._snapshot = snapshot
		self._adopt_model_snapshot(snapshot)

		if snapshot is None:
			if self.preview_panel is not None:
				self.preview_panel.SetMessage(
					_("Open an atomic model code block to display its Experimental Frame.")
				)
			self._set_status(_("No atomic model to validate."))
			self.run_button.Disable()
			self.store_ef_checkbox.Disable()
			return None

		model_info = snapshot["model_info"]
		archive = snapshot.get("archive") or ""
		self.run_button.Enable()
		self.store_ef_checkbox.Enable(bool(archive))

		try:
			components, _used_ai = self._active_ef_components(snapshot)
			structure = validator.build_experimental_frame_structure(
				model_info, components
			)
		except Exception as error:
			if self.preview_panel is not None:
				self.preview_panel.SetMessage(
					_("Unable to build the Experimental Frame: %s") % error
				)
			return None

		self._current_structure = structure
		if self.preview_panel is not None:
			self.preview_panel.SetStructure(structure)
		self._sync_ef_code_editor(components)

		if not self._busy and not self._stale and self._result is None:
			self._set_status(
				_("Experimental Frame ready. Run it to simulate the atomic model.")
			)
		return structure

	def activate(self):
		"""Refresh the panel when it is shown."""
		self._snapshot = self._model_snapshot()
		self.RefreshPreview(self._snapshot)
		if self._snapshot is not None and not self._busy:
			model_info = self._snapshot["model_info"]
			if self._result is None:
				self.log_ctrl.SetValue(
					_(
						"No simulation result for '%s'. Click 'Run Experimental Frame'."
					)
					% model_info.get("label", "")
				)
				self.trace_ctrl.SetValue(
					_(
						"No simulation trace for '%s'. Click 'Run Experimental "
						"Frame'."
					)
					% model_info.get("label", "")
				)

	def notify_editor_modified(self, page=None):
		"""Mark the previous simulation result as outdated."""
		if page is not None and not self.is_model_page(page):
			return
		self._stale = True
		self._set_status(
			_(
				"Code changed. Run the Experimental Frame to simulate the "
				"current code."
			)
		)

	def _on_progress(self, message):
		message = str(message or "")
		if message:
			self._set_status(message)

	def _apply_result(self, result, snapshot=None):
		if result is None:
			result = {}
		if snapshot is not None:
			self._last_source_sha256 = snapshot.get("source_sha256", "")

		self._result = result
		self._stale = False

		if result.get("structure"):
			self._current_structure = result["structure"]
			if self.preview_panel is not None:
				self.preview_panel.SetStructure(result["structure"])
		elif self.preview_panel is not None and self.preview_panel.GetLayout() is None:
			error = result.get("error") or result.get("status") or ""
			self.preview_panel.SetMessage(
				_("No Experimental Frame available: %s") % error
			)

		log_text = str(result.get("log") or result.get("error") or "")
		self.log_ctrl.SetValue(log_text)
		trace_text = str(result.get("trace_text") or "")
		if not trace_text:
			error = str(result.get("error") or result.get("status") or "")
			trace_text = _("No simulation trace available.")
			if error:
				trace_text = f"{trace_text}\n{error}"
		self.trace_ctrl.SetValue(trace_text)

		status = str(result.get("status") or "")
		if result.get("success"):
			message = _("Simulation succeeded")
			if result.get("cache") == "hit":
				message += _(" (cached Experimental Frame)")
			if result.get("used_ai"):
				message += _(" (AI Experimental Frame)")
			elapsed = result.get("elapsed")
			if elapsed:
				message += f" ({elapsed} s)"
			self._set_status(message)
		elif status == "cancelled":
			self._set_status(_("Simulation stopped."))
		else:
			error = result.get("error") or status or _("unknown error")
			self._set_status(_("Simulation failed: %s") % error)

	def _current_source_sha256(self):
		snapshot = self._model_snapshot()
		return snapshot.get("source_sha256", "") if snapshot else ""

	def RunExperimentalFrame(
		self,
		duration=None,
		timeout=None,
		store_ef=None,
		stop_event=None,
		progress=None,
		snapshot=None,
	):
		"""Run the Experimental Frame on the current editor code.

		This method is synchronous and safe to call from tests. The GUI
		button runs it in a background thread and marshals updates to the UI.
		"""
		snapshot = snapshot or self._model_snapshot()
		if snapshot is not None:
			self._snapshot = snapshot

		if snapshot is None:
			message = _(
				"No atomic model is available to simulate in an Experimental Frame."
			)
			result = {
				"success": False,
				"status": "failed",
				"error": message,
				"log": message,
				"warnings": [],
				"cache": "off",
				"used_ai": False,
				"structure": None,
				"trace": {},
				"trace_text": "",
				"archive": "",
				"duration": float(duration or 10.0),
				"elapsed": 0.0,
			}
			self._RunOnUi(self._apply_result, result, snapshot)
			return result

		if store_ef is None:
			store_ef = bool(
				self.store_ef_checkbox.IsEnabled()
				and self.store_ef_checkbox.GetValue()
			)

		if progress is None:

			def progress(**kwargs):
				message = str(kwargs.get("message") or "")
				if message:
					self._RunOnUi(self._on_progress, message)

		ef_components, ef_used_ai = self._active_ef_components(snapshot)
		result = _run_editor_experimental_frame(
			snapshot,
			stop_event=stop_event,
			store_ef=bool(store_ef),
			duration=duration,
			timeout=timeout,
			progress=progress,
			ef_components=ef_components,
			used_ai=ef_used_ai,
		)
		self._RunOnUi(self._apply_result, result, snapshot)
		return result

	def _on_run(self, event):
		if self._busy:
			return

		snapshot = self._model_snapshot()
		if snapshot is None:
			self.activate()
			return

		self._busy = True
		self._stop_event = threading.Event()
		stop_event = self._stop_event
		source_sha256 = snapshot.get("source_sha256", "")

		self.run_button.Disable()
		self.stop_button.Enable()
		self.progress_indicator.Show()
		self.progress_indicator.Start()
		self._set_status(_("Running the Experimental Frame..."))
		self.Layout()

		def worker():
			try:
				result = self.RunExperimentalFrame(
					stop_event=stop_event,
					snapshot=snapshot,
				)
			except Exception as error:
				result = {
					"success": False,
					"status": "failed",
					"error": f"{type(error).__name__}: {error}",
					"log": traceback.format_exc(),
					"warnings": [],
					"cache": "off",
					"used_ai": False,
					"structure": None,
					"trace": {},
					"trace_text": "",
					"archive": snapshot.get("archive", ""),
					"elapsed": 0.0,
				}
				self._RunOnUi(self._apply_result, result, snapshot)
			finally:
				wx.CallAfter(self._on_run_finished, source_sha256)

		threading.Thread(
			target=worker,
			name="EditorExperimentalFrame",
			daemon=True,
		).start()

	def _on_stop(self, event):
		if self._busy and self._stop_event is not None:
			self._stop_event.set()
			self.stop_button.Disable()
			self._set_status(_("Stopping the Experimental Frame simulation..."))

	def _on_run_finished(self, source_sha256):
		if not self or self.IsBeingDeleted():
			return
		self._busy = False
		self._stop_event = None
		self.run_button.Enable()
		self.stop_button.Disable()
		self.progress_indicator.Stop()
		self.progress_indicator.Hide()
		self.Layout()

		current_sha256 = self._current_source_sha256()
		if current_sha256 and source_sha256 and current_sha256 != source_sha256:
			self._stale = True
			self._set_status(
				_(
					"Code changed since the simulation. Run the Experimental "
					"Frame again."
				)
			)


class AIEditorAssistantPanel(wx.Panel, AI_SessionMixin):
	"""Bottom-docked Ask/Build assistant for the active code editor."""

	### Bounded Build-mode conversation sent to the LLM (user/assistant turns)
	MAX_HISTORY_MESSAGES = 6

	### Maximum characters kept per history message
	MAX_HISTORY_MESSAGE_CHARS = 6000

	def __init__(self, parent, editor_host=None):
		super().__init__(parent)
		self.editor_host = editor_host or parent
		
		# Initialize AI session mixin
		AI_SessionMixin.__init__(self)
		
		# Set model name from editor host if available
		model_name = self._get_editor_model_label()
		if model_name:
			self.model_name = model_name
		
		self._busy = False
		self._stop_event = None
		self._target_page = None
		self._target_start = 0
		self._target_end = 0
		self._target_text = ""
		self._whole_document = False
		self._ask_messages = []
		self._ask_context_signature = None
		self._build_messages = []
		self._session_choices = []
		self._attachments = []

		self.SetMinSize((-1, 80))
		main_sizer = wx.BoxSizer(wx.VERTICAL)

		# ============================================================
		# Header
		# ============================================================
		header = wx.BoxSizer(wx.HORIZONTAL)

		self.mode_choice = wx.RadioBox(
			self,
			label=_("Mode"),
			choices=[_("Ask"), _("Build")],
			majorDimension=2,
			style=wx.RA_SPECIFY_COLS,
		)
		self.mode_choice.Bind(wx.EVT_RADIOBOX, self._on_mode_changed)

		params = getattr(builtins, "PARAMS_IA", {})
		self.mode_choice.SetSelection(
			1 if params.get("AI_EDITOR_MODE", 0) == 1 else 0
		)

		header.Add(
			self.mode_choice,
			0,
			wx.RIGHT | wx.EXPAND,
			8,
		)

		# Prompt
		self.prompt_input = wx.TextCtrl(
			self,
			style=wx.TE_MULTILINE | wx.TE_PROCESS_ENTER,
			size=(-1, 55),
		)
		self.prompt_input.SetHint(
			_("Ask a question or describe the code change...")
		)
		self.prompt_input.Bind(wx.EVT_TEXT, self._on_prompt_changed)
		self.prompt_input.Bind(wx.EVT_KEY_DOWN, self._on_prompt_key_down)

		header.Add(
			self.prompt_input,
			1,
			wx.RIGHT | wx.EXPAND,
			8,
		)

		# Clear button
		self.clear_prompt_button = wx.Button(
			self,
			label=_("Clear"),
		)
		self.clear_prompt_button.Bind(
			wx.EVT_BUTTON,
			self._on_clear_prompt,
		)
		self.clear_prompt_button.Disable()

		header.Add(
			self.clear_prompt_button,
			0,
			wx.RIGHT | wx.ALIGN_CENTER_VERTICAL,
			5,
		)

		# Ask / Build button
		self.run_button = wx.Button(
			self,
			label=_("Ask"),
		)
		self.run_button.Bind(
			wx.EVT_BUTTON,
			self._on_run,
		)

		header.Add(
			self.run_button,
			0,
			wx.RIGHT | wx.ALIGN_CENTER_VERTICAL,
			5,
		)

		# Stop button
		self.stop_button = wx.Button(
			self,
			label=_("Stop"),
		)
		self.stop_button.Bind(
			wx.EVT_BUTTON,
			self._on_stop,
		)
		self.stop_button.Disable()

		header.Add(
			self.stop_button,
			0,
			wx.RIGHT | wx.ALIGN_CENTER_VERTICAL,
			5,
		)

		# ============================================================
		# Activity indicator
		#
		# The indicator is placed at the far right of the header,
		# next to the Stop button.
		# ============================================================
		self.progress_indicator = wx.ActivityIndicator(
			self,
			wx.NewIdRef(),
			size=(24, 24),
		)
		self.progress_indicator.Hide()

		header.Add(
			self.progress_indicator,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			4,
		)

		main_sizer.Add(
			header,
			0,
			wx.ALL | wx.EXPAND,
			8,
		)

		# ============================================================
		# Model selection
		# ============================================================
		model_row = wx.BoxSizer(wx.HORIZONTAL)

		self.model_label = wx.StaticText(
			self,
			label=_("Model:"),
		)

		model_row.Add(
			self.model_label,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			8,
		)

		self.model_choice = wx.ComboBox(
			self,
			wx.NewIdRef(),
			value=self._get_current_model(),
			choices=[
				self._get_current_model()
			] if self._get_current_model() else [],
			style=wx.CB_READONLY,
		)

		self.model_choice.Bind(
			wx.EVT_COMBOBOX,
			self._on_model_changed,
		)

		model_row.Add(
			self.model_choice,
			1,
			wx.RIGHT | wx.EXPAND,
			8,
		)

		self.refresh_models_button = wx.BitmapButton(
			self,
			wx.NewIdRef(),
			load_and_resize_image("db_refresh.png"),
			size=(28, 28),
		)

		self.refresh_models_button.SetToolTip(
			_("Refresh available models")
		)

		self.refresh_models_button.Bind(
			wx.EVT_BUTTON,
			self._on_refresh_models,
		)

		model_row.Add(
			self.refresh_models_button,
			0,
		)

		# Reopen the coupled-model AI assistant (saved .cmd models only)
		self.coupled_ai_button = wx.Button(
			self,
			label=_("Modify with AI..."),
		)
		self.coupled_ai_button.SetToolTip(
			_("Reopen the AI assistant that generated this coupled model")
		)
		self.coupled_ai_button.Bind(
			wx.EVT_BUTTON,
			self._on_edit_coupled_with_ai,
		)
		self.coupled_ai_button.Hide()

		model_row.Add(
			self.coupled_ai_button,
			0,
			wx.LEFT | wx.ALIGN_CENTER_VERTICAL,
			5,
		)

		main_sizer.Add(
			model_row,
			0,
			wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND,
			8,
		)

		# ============================================================
		# Session management (.amd / .cmd archives only)
		# ============================================================
		session_row = wx.BoxSizer(wx.HORIZONTAL)

		self.session_label = wx.StaticText(
			self,
			label=_("Session:"),
		)

		session_row.Add(
			self.session_label,
			0,
			wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
			8,
		)

		self.session_choice = wx.Choice(self, wx.NewIdRef())

		self.session_choice.Bind(
			wx.EVT_CHOICE,
			self._on_session_selected,
		)

		session_row.Add(
			self.session_choice,
			1,
			wx.RIGHT | wx.EXPAND,
			8,
		)

		self.session_new_button = wx.Button(
			self,
			label=_("New"),
		)
		self.session_new_button.SetToolTip(
			_("Start a new AI session")
		)
		self.session_new_button.Bind(
			wx.EVT_BUTTON,
			self._on_new_session,
		)

		session_row.Add(
			self.session_new_button,
			0,
			wx.RIGHT | wx.ALIGN_CENTER_VERTICAL,
			5,
		)

		self.session_load_button = wx.Button(
			self,
			label=_("Load"),
		)
		self.session_load_button.SetToolTip(
			_("Load the selected AI session")
		)
		self.session_load_button.Bind(
			wx.EVT_BUTTON,
			self._on_load_session,
		)

		session_row.Add(
			self.session_load_button,
			0,
			wx.RIGHT | wx.ALIGN_CENTER_VERTICAL,
			5,
		)

		self.session_delete_button = wx.Button(
			self,
			label=_("Delete"),
		)
		self.session_delete_button.SetToolTip(
			_("Delete the selected AI session")
		)
		self.session_delete_button.Bind(
			wx.EVT_BUTTON,
			self._on_delete_session,
		)

		session_row.Add(
			self.session_delete_button,
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)

		main_sizer.Add(
			session_row,
			0,
			wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND,
			8,
		)

		# ============================================================
		# Code context
		# ============================================================
		self.include_code_context = wx.CheckBox(
			self,
			label=_("Use active code as context"),
		)

		self.include_code_context.SetValue(True)

		main_sizer.Add(
			self.include_code_context,
			0,
			wx.LEFT | wx.RIGHT | wx.BOTTOM,
			8,
		)

		# ============================================================
		# Attached files
		# ============================================================
		attachments_row = wx.BoxSizer(wx.HORIZONTAL)

		self.attach_button = wx.Button(
			self,
			label=_("Attach files..."),
		)
		self.attach_button.SetToolTip(
			_(
				"Attach TXT or PDF files. Their text is extracted locally "
				"and added to the prompt; scanned PDFs require OCR."
			)
		)
		self.attach_button.Bind(
			wx.EVT_BUTTON,
			self._on_attach_files,
		)

		attachments_row.Add(
			self.attach_button,
			0,
			wx.RIGHT | wx.ALIGN_CENTER_VERTICAL,
			8,
		)

		self.attachments_label = wx.StaticText(
			self,
			label=_("No file attached."),
		)

		attachments_row.Add(
			self.attachments_label,
			1,
			wx.RIGHT | wx.ALIGN_CENTER_VERTICAL,
			8,
		)

		self.clear_attachments_button = wx.Button(
			self,
			label=_("Clear"),
		)
		self.clear_attachments_button.Bind(
			wx.EVT_BUTTON,
			self._on_clear_attachments,
		)
		self.clear_attachments_button.Disable()

		attachments_row.Add(
			self.clear_attachments_button,
			0,
			wx.ALIGN_CENTER_VERTICAL,
		)

		main_sizer.Add(
			attachments_row,
			0,
			wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND,
			8,
		)

		# ============================================================
		# Output
		# ============================================================
		self.output = wx.TextCtrl(
			self,
			style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
			size=(-1, 110),
		)

		main_sizer.Add(
			self.output,
			1,
			wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND,
			8,
		)

		self.SetSizer(main_sizer)

		self._on_mode_changed(None)
		self._update_model_controls()
		
		# Load session if .amd model
		self.on_panel_load()
		
		# Bind close event for auto-save
		self.Bind(wx.EVT_WINDOW_DESTROY, self.on_panel_close)

	@staticmethod
	def _model_setting_key(provider):
		return {
			"ChatGPT": "CHATGPT_MODEL",
			"Ollama": "OLLAMA_MODEL",
			"LM Studio": "LMSTUDIO_MODEL",
		}.get(provider)

	def _get_editor_model_label(self):
		"""Return the label of the model edited by the host editor.

		The host ``cb`` attribute is not always a canvas Block: it can also
		be a :class:`DEVSComponent` (opened from the model properties) or a
		plugin module. In that case the label is looked up on the attached
		Block, falling back to the python file name.
		"""
		model = getattr(self.editor_host, "cb", None)

		if model is None:
			return None

		label = getattr(model, "label", None)
		if label:
			return str(label)

		get_block = getattr(model, "getBlock", None)
		if callable(get_block):
			try:
				block = get_block()
			except Exception:
				block = None
			label = getattr(block, "label", None)
			if label:
				return str(label)

		python_path = getattr(model, "python_path", "") or ""
		if python_path:
			return os.path.splitext(os.path.basename(python_path))[0]

		return None

	def _get_current_model(self):
		provider = getattr(
			builtins,
			"SELECTED_IA",
			"",
		)

		key = self._model_setting_key(provider)

		defaults = {
			"ChatGPT": "gpt-4.1-nano",
			"Ollama": "mistral",
			"LM Studio": "",
		}

		return (
			getattr(
				builtins,
				"PARAMS_IA",
				{},
			).get(
				key,
				defaults.get(provider, ""),
			)
			if key
			else ""
		)

	def _update_model_controls(self):
		provider = getattr(
			builtins,
			"SELECTED_IA",
			"",
		)

		show_model = provider in (
			"ChatGPT",
			"Ollama",
			"LM Studio",
		)

		current_model = self._get_current_model()

		self.model_choice.Clear()

		if current_model:
			self.model_choice.Append(current_model)
			self.model_choice.SetValue(current_model)

		# Update model name from editor host if available
		new_model_name = self._get_editor_model_label()
		new_archive = self._get_archive_path()

		if new_model_name and (
			self.model_name != new_model_name
			or self._session_archive != new_archive
		):
			# Save the current conversation in the archive it belongs to
			# (the editor host already points to the new model at this point)
			if (
				self.model_name
				and self._session_archive
				and (self._ask_messages or self._build_messages)
			):
				self.store_session(archive=self._session_archive)

			# Switch to the new model and its own session
			self.model_name = new_model_name
			self._session_archive = new_archive
			self._session_loaded = False
			self._active_session_id = None
			self._session_title = None
			self._session_created_at = None
			self._ask_messages = []
			self._build_messages = []
			self._ask_context_signature = None
			self._attachments = []
			self.prompt_input.Clear()
			self.output.Clear()
		elif new_archive:
			self._session_archive = new_archive

		# Load the last stored session the first time the panel is shown
		self.on_panel_load()

		self.model_label.Show(show_model)
		self.model_choice.Show(show_model)
		self.refresh_models_button.Show(show_model)

		### reopen the coupled-model assistant (saved .cmd models with a session)
		show_coupled_ai = False

		if show_model and new_archive and self.is_cmd_model():
			try:
				import AICoupledSession

				show_coupled_ai = bool(AICoupledSession.list_sessions(new_archive))
			except Exception:
				show_coupled_ai = False

		self.coupled_ai_button.Show(show_coupled_ai)

		self._refresh_attachments()
		self._refresh_session_controls()

		self.Layout()

	def _on_edit_coupled_with_ai(self, event):
		"""Reopen the coupled-model AI assistant of the edited model."""
		model = self._get_model()

		if model is None:
			return

		### the editor host may hold a DEVSComponent instead of the Block
		block = model

		if not hasattr(block, "GetShapeList"):
			get_block = getattr(model, "getBlock", None)

			if callable(get_block):
				try:
					block = get_block() or block
				except Exception:
					block = model

		from AIPrompterDialog import edit_coupled_model_with_ai

		edit_coupled_model_with_ai(block, self)

		self._update_model_controls()

	def _on_refresh_models(self, event):
		provider = getattr(
			builtins,
			"SELECTED_IA",
			"",
		)

		params = getattr(
			builtins,
			"PARAMS_IA",
			{},
		)

		try:
			if provider == "ChatGPT":
				adapter = ChatGPTDevsAdapter(
					api_key=params.get("CHATGPT_API_KEY"),
					model_name=self._get_current_model(),
				)
				models = adapter.get_available_models()

			elif provider == "Ollama":
				models = OllamaDevsAdapter.get_available_models()

			elif provider == "LM Studio":
				adapter = LMStudioDevsAdapter(
					base_url=params.get(
						"LMSTUDIO_BASE_URL",
						"http://localhost:1234/v1",
					),
					model_name=self._get_current_model(),
				)
				models = adapter.get_available_models()

			else:
				return

			if not models:
				raise RuntimeError(
					_("No models are available from the selected provider.")
				)

			current_model = self._get_current_model()

			self.model_choice.Clear()
			self.model_choice.AppendItems(models)

			self.model_choice.SetValue(
				current_model
				if current_model in models
				else models[0]
			)

			self._on_model_changed(None)

		except Exception as error:
			wx.MessageBox(
				_("Could not refresh models:\n%s") % error,
				_("Model Refresh Failed"),
				wx.OK | wx.ICON_ERROR,
			)

	def _on_model_changed(self, event):
		key = self._model_setting_key(
			getattr(
				builtins,
				"SELECTED_IA",
				"",
			)
		)

		if key is None:
			return

		model_name = self.model_choice.GetValue().strip()

		params = getattr(
			builtins,
			"PARAMS_IA",
			{},
		)

		if params.get(key) != model_name:
			params[key] = model_name
			builtins.PARAMS_IA = params

			AdapterFactory.reset_instance()
			self._ask_context_signature = None

	# ================================================================
	# Session management
	# ================================================================
	def _refresh_session_controls(self):
		"""Populate the session row from the model archive."""
		is_zip = self.is_zip_model()

		for widget in (
			self.session_label,
			self.session_choice,
			self.session_new_button,
			self.session_load_button,
			self.session_delete_button,
		):
			widget.Show(is_zip)

		if not is_zip:
			self.session_choice.Clear()
			self._session_choices = []
			self.Layout()
			return

		sessions = self.list_sessions()
		self._session_choices = sessions

		self.session_choice.Clear()

		active_index = -1

		for index, record in enumerate(sessions):
			title = (
				record.get("title")
				or record.get("session_id")
				or _("Untitled session")
			)

			stamp = (
				record.get("updated_at")
				or record.get("timestamp")
				or ""
			)[:19].replace("T", " ")

			label = f"{title}  [{stamp}]" if stamp else title

			self.session_choice.Append(label)

			if record.get("session_id") == self._active_session_id:
				active_index = index

		if active_index >= 0:
			self.session_choice.SetSelection(active_index)
		elif sessions:
			self.session_choice.SetSelection(0)

		self.session_load_button.Enable(bool(sessions) and not self._busy)
		self.session_delete_button.Enable(bool(sessions) and not self._busy)
		self.session_new_button.Enable(not self._busy)
		self.session_choice.Enable(bool(sessions) and not self._busy)

		self.Layout()

	def _selected_session_record(self):
		"""Return the session metadata currently selected in the row."""
		index = self.session_choice.GetSelection()

		if 0 <= index < len(self._session_choices):
			return self._session_choices[index]

		return None

	def _on_session_selected(self, event):
		"""Enable the action buttons when a session is selected."""
		record = self._selected_session_record()

		self.session_load_button.Enable(
			record is not None and not self._busy
		)
		self.session_delete_button.Enable(
			record is not None and not self._busy
		)

		if event is not None and hasattr(event, "Skip"):
			event.Skip()

	def _on_new_session(self, event):
		"""Start a new empty session without touching the archive yet."""
		if self._busy:
			return

		self._save_current_session_if_needed()
		self.create_session()
		self._refresh_session_controls()

		self.output.SetValue(
			_("New AI session started. It will be saved with the next request.")
		)

	def _save_current_session_if_needed(self):
		"""Persist the current conversation before replacing it."""
		session_data = self._get_current_session()

		has_content = bool(
			session_data
			and (
				str(session_data.get("prompt") or "").strip()
				or session_data.get("messages")
				or session_data.get("build_messages")
			)
		)

		if not has_content:
			return False

		self.ensure_active_session()

		return self.store_session()

	def _on_load_session(self, event):
		"""Load the selected session into the panel."""
		if self._busy:
			return

		record = self._selected_session_record()

		if record is None:
			return

		### Keep the conversation being replaced
		if record.get("session_id") != self._active_session_id:
			self._save_current_session_if_needed()

		session_data = self.load_session(
			session_id=record.get("session_id")
		)

		if session_data is None:
			wx.MessageBox(
				_("Could not load the selected AI session."),
				_("Session Load Failed"),
				wx.OK | wx.ICON_ERROR,
			)
			return

		self._restore_session_to_ui(session_data)
		self._session_loaded = True
		self._refresh_session_controls()

		self.output.SetValue(
			_("Session loaded: %s")
			% (
				self._session_title
				or record.get("title")
				or record.get("session_id")
			)
		)

	def _on_delete_session(self, event):
		"""Delete the selected session from the model archive."""
		if self._busy:
			return

		record = self._selected_session_record()

		if record is None:
			return

		title = (
			record.get("title")
			or record.get("session_id")
			or _("this session")
		)

		if (
			wx.MessageBox(
				_("Delete the AI session '%s'?") % title,
				_("Delete Session"),
				wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
			)
			!= wx.YES
		):
			return

		if not self.delete_session(record.get("session_id")):
			wx.MessageBox(
				_("Could not delete the selected AI session."),
				_("Session Delete Failed"),
				wx.OK | wx.ICON_ERROR,
			)
			return

		### The deleted session was the one being edited: start over
		if self._active_session_id is None:
			self._ask_messages = []
			self._build_messages = []
			self._ask_context_signature = None

		self._refresh_session_controls()

		self.output.SetValue(_("Session deleted."))

	def _on_mode_changed(self, event):
		ask_mode = self.mode_choice.GetSelection() == 0

		params = getattr(
			builtins,
			"PARAMS_IA",
			{},
		)

		params["AI_EDITOR_MODE"] = 0 if ask_mode else 1
		builtins.PARAMS_IA = params

		self.run_button.SetLabel(
			_("Ask") if ask_mode else _("Build")
		)

		self.include_code_context.Show(ask_mode)

		self.Layout()

	def _on_prompt_changed(self, event):
		self.clear_prompt_button.Enable(
			bool(self.prompt_input.GetValue())
			and not self._busy
		)

		event.Skip()

	def _on_prompt_key_down(self, event):
		if event.GetKeyCode() in (
			wx.WXK_RETURN,
			wx.WXK_NUMPAD_ENTER,
		):
			if event.ShiftDown():
				self.prompt_input.WriteText("\n")
			else:
				self._on_run(event)

			return

		event.Skip()

	def _on_clear_prompt(self, event):
		if self._busy:
			return

		self.prompt_input.Clear()
		self.prompt_input.SetFocus()

	def _on_attach_files(self, event):
		"""Select TXT or PDF files whose text is added to the prompt."""
		if self._busy:
			return

		provider = getattr(builtins, "SELECTED_IA", "")

		if not provider:
			self.output.SetValue(
				_("Select an AI provider in Preferences first.")
			)
			return

		wildcard = _(
			"Text and PDF files (*.txt;*.md;*.pdf)|*.txt;*.md;*.pdf|"
			"All files (*.*)|*.*"
		)

		dlg = wx.FileDialog(
			self,
			message=_("Attach files to the prompt"),
			wildcard=wildcard,
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE,
		)

		if dlg.ShowModal() != wx.ID_OK:
			dlg.Destroy()
			return

		paths = dlg.GetPaths()
		dlg.Destroy()

		errors = []
		known = {attachment.path for attachment in self._attachments}

		with wx.BusyCursor():
			for path in paths:
				if os.path.abspath(path) in known:
					continue

				try:
					attachment = load_attachment(path)
				except AIFileError as error:
					errors.append(str(error))
					continue

				self._attachments.append(attachment)
				known.add(attachment.path)

		self._refresh_attachments()

		if errors:
			self.output.AppendText(
				_("\n\nCannot attach file:\n%s") % "\n".join(errors)
			)

	def _on_clear_attachments(self, event):
		"""Remove every attached file."""
		if self._busy:
			return

		self._attachments = []
		self._refresh_attachments()

	def _refresh_attachments(self):
		"""Update the attachment summary and Clear button."""
		self.attachments_label.SetLabel(
			summarize_attachments(self._attachments)
		)
		self.attachments_label.SetToolTip(
			"\n".join(
				attachment.name for attachment in self._attachments
			)
		)
		self.clear_attachments_button.Enable(
			bool(self._attachments) and not self._busy
		)
		self.Layout()

	def _on_run(self, event):
		if self._busy:
			return

		prompt = self.prompt_input.GetValue().strip()

		if not prompt:
			return

		selected_ia = getattr(
			builtins,
			"SELECTED_IA",
			"",
		)

		if not selected_ia:
			self.output.SetValue(
				_("Select an AI provider in Preferences first.")
			)
			return

		try:
			page = (
				self.editor_host
				.GetNoteBook()
				.GetCurrentPage()
			)

			if page is None:
				raise RuntimeError(
					_("Open a code file before using the AI assistant.")
				)

			start, end = page.GetSelection()
			start, end = min(start, end), max(start, end)

			self._whole_document = start == end

			if self._whole_document:
				start, end = 0, page.GetLength()
				target_text = page.GetText()
			else:
				target_text = page.GetTextRange(
					start,
					end,
				)

			adapter = AdapterFactory.get_adapter_instance(
				self.editor_host,
				getattr(
					builtins,
					"PARAMS_IA",
					{},
				),
			)

			if adapter is None:
				return

		except Exception as error:
			self.output.SetValue(str(error))
			return

		self._target_page = page
		self._target_start = start
		self._target_end = end
		self._target_text = target_text

		mode = self.mode_choice.GetSelection()

		# Attachments are added to this request only. The original prompt is
		# kept in the conversation history so large documents are not stored
		# in the session nor re-sent on every turn.
		request_prompt = compose_prompt(prompt, self._attachments)

		# Disable the editor while AI is generating code
		page.SetReadOnly(True)

		# Always include base system prompt with DEVS guidelines
		base_system_prompt = (
			"Follow this DEVSimPy model and simulator context when relevant:\n"
			+ adapter.base_prompt
		)

		messages_history = None

		if mode == 0:
			include_context = (
				self.include_code_context.GetValue()
			)

			context_signature = (
				selected_ia,
				self._get_current_model(),
				target_text if include_context else "",
			)

			if context_signature != self._ask_context_signature:
				self._ask_messages = []
				self._ask_context_signature = context_signature

				self.output.Clear()

				# Always add base system prompt
				self._ask_messages.append(
					{
						"role": "system",
						"content": base_system_prompt,
					}
				)

				# Optionally add code context if enabled and available
				if include_context and target_text:
					self._ask_messages.append(
						{
							"role": "system",
							"content": (
								"Use the following active source "
								"code as context. Respond naturally to "
								"the user's actual prompt; do not summarize "
								"or modify the code unless asked. A greeting "
								"or general question should receive a normal "
								"response."
								f"\n\n```python\n{target_text}\n```"
							),
						}
					)

			messages_history = (
				self._ask_messages
				+ [
					{
						"role": "user",
						"content": request_prompt,
					}
				]
			)

			if self.output.GetLastPosition():
				self.output.AppendText("\n\n")

			if self._attachments:
				self.output.AppendText(
					_("[{count} attached file(s) added to the prompt]\n").format(
						count=len(self._attachments)
					)
				)

			self.output.AppendText(
				f"User: {prompt}\nAssistant: "
			)

		else:
			self.output.SetValue(
				_("Building code change...\n")
			)

		self._stop_event = threading.Event()
		self._busy = True

		self.run_button.Disable()
		self.clear_prompt_button.Disable()
		self.stop_button.Enable()
		self.model_choice.Disable()
		self.refresh_models_button.Disable()
		self.session_choice.Disable()
		self.session_new_button.Disable()
		self.session_load_button.Disable()
		self.session_delete_button.Disable()
		self.attach_button.Disable()
		self.clear_attachments_button.Disable()

		# ------------------------------------------------------------
		# Show activity indicator
		# ------------------------------------------------------------
		self.progress_indicator.Show()
		self.progress_indicator.Start()

		self.Layout()

		worker = threading.Thread(
			target=self._run_request,
			args=(
				adapter,
				request_prompt,
				target_text,
				mode,
				self._stop_event,
				messages_history,
			),
			kwargs={"history_prompt": prompt},
			daemon=True,
		)

		worker.start()

	def _run_request(
		self,
		adapter,
		prompt,
		code,
		mode,
		stop_event,
		messages_history,
		history_prompt=None,
	):
		try:
			# Provider preflight (LM Studio server up, model loaded, ...)
			ensure_ready = getattr(adapter, "ensure_ready", None)

			if callable(ensure_ready):
				ensure_ready()

			# Static DEVSimPy guidelines go to the system role; the user
			# message carries only the changing code and request.
			system_prompt = adapter.system_prompt()

			if mode == 0:
				full_prompt = prompt
			else:
				full_prompt = adapter.modify_model_prompt(
					code,
					prompt,
				)

				# Build mode: send a bounded conversation so the model can
				# build on previous requests and generated code.
				messages_history = (
					[{"role": "system", "content": system_prompt}]
					+ self._bounded_build_history()
					+ [{"role": "user", "content": full_prompt}]
				)

			result = adapter.generate_output(
				full_prompt,
				system_prompt=system_prompt,
				messages_history=messages_history,
				on_token=lambda token: wx.CallAfter(
					self._append_output,
					token,
				),
				stop_event=stop_event,
			)

			if mode == 1 and result:
				result = adapter.parse_codeblock_marker(
					result
				)

			wx.CallAfter(
				self._finish_request,
				result,
				None,
				mode,
				stop_event.is_set(),
				messages_history,
				prompt,
				history_prompt=history_prompt,
			)

		except Exception as error:
			wx.CallAfter(
				self._finish_request,
				None,
				error,
				mode,
				stop_event.is_set(),
				messages_history,
				prompt,
				history_prompt=history_prompt,
			)

	def _bounded_build_history(self):
		"""Return the Build-mode conversation, bounded for the request."""
		history = []

		for message in getattr(self, "_build_messages", []) or []:
			if not isinstance(message, dict):
				continue

			role = message.get("role")

			if role not in ("user", "assistant"):
				continue

			content = message.get("content")

			if not isinstance(content, str):
				continue

			if len(content) > self.MAX_HISTORY_MESSAGE_CHARS:
				content = content[: self.MAX_HISTORY_MESSAGE_CHARS] + "\n...[truncated]"

			history.append({"role": role, "content": content})

		return history[-self.MAX_HISTORY_MESSAGES :]

	def _record_build_turn(self, user_prompt, result):
		"""Append a completed Build request to the conversation history."""
		if not user_prompt:
			return

		self._build_messages = (
			self._bounded_build_history()
			+ [
				{"role": "user", "content": user_prompt},
				{"role": "assistant", "content": result or ""},
			]
		)[-self.MAX_HISTORY_MESSAGES :]

	def _append_output(self, text):
		self.output.AppendText(text)
		self.output.ShowPosition(
			self.output.GetLastPosition()
		)

	def _finish_request(
		self,
		result,
		error,
		mode,
		cancelled,
		messages_history,
		user_prompt=None,
		history_prompt=None,
	):
		# Check if the panel is still valid before updating controls
		if not self.IsShown():
			return

		try:
			self._busy = False

			self.run_button.Enable(True)
			self.clear_prompt_button.Enable(
				bool(self.prompt_input.GetValue())
			)
			self.stop_button.Disable()
			self.model_choice.Enable()
			self.refresh_models_button.Enable()
			self.attach_button.Enable()
			self.clear_attachments_button.Enable(
				bool(self._attachments)
			)

			# --------------------------------------------------------
			# Stop and hide activity indicator
			# --------------------------------------------------------
			self.progress_indicator.Stop()
			self.progress_indicator.Hide()

			self.Layout()

			# Re-enable the editor after AI is done
			if self._target_page:
				self._target_page.SetReadOnly(False)

		except Exception:  # noqa: S110
			# Silently ignore errors when updating controls -
			# the window may be closing
			pass

		if cancelled:
			self.output.AppendText(
				_("\n\nRequest stopped; no code changes were applied.")
			)

			self._refresh_session_controls()

		elif error is not None:
			self.output.AppendText(
				_("\n\nRequest failed: %s") % error
			)

			self._refresh_session_controls()

		elif mode == 1:
			# Never write an empty (or whitespace-only) result into the model
			if not result or not result.strip():
				self.output.AppendText(
					_(
						"\n\nNo code was generated; "
						"the model was not modified."
					)
				)
				self._refresh_session_controls()
				return

			page = self._target_page

			if page is None:
				self.output.AppendText(
					_(
						"\n\nNo code editor page is available; "
						"the result was not applied."
					)
				)
				self._refresh_session_controls()
				return

			current_text = (
				page.GetText()
				if self._whole_document
				else page.GetTextRange(
					self._target_start,
					self._target_end,
				)
			)

			if current_text != self._target_text:
				self.output.AppendText(
					_(
						"\n\nThe code changed while the request "
						"was running; the result was not applied."
					)
				)
				self._refresh_session_controls()
				return

			page.BeginUndoAction()

			try:
				page.SetTargetStart(self._target_start)
				page.SetTargetEnd(self._target_end)
				page.ReplaceTarget(result)

				# Mark the page as modified exactly like a user edit
				self.editor_host.GetNoteBook().MarkCurrentPageAsModified()

			finally:
				page.EndUndoAction()

			# Notify user that code has changed
			self.output.AppendText(
				_(
					"\n\nCode generated successfully! "
					"The new atomic model code has been loaded."
				)
			)

			self.output.AppendText(
				_("\nPlease review the changes and save if needed.")
			)

			# Keep a bounded Build-mode conversation for the next request
			self._record_build_turn(
				history_prompt or user_prompt, result
			)

			# Persist the updated session in the model archive
			self.ensure_active_session()
			self.store_session()
			self._refresh_session_controls()

		elif mode == 0:
			stored_messages = list(messages_history or [])

			# The request prompt may include attached file text; store the
			# original prompt so documents are not persisted in the session.
			if (
				history_prompt is not None
				and stored_messages
				and stored_messages[-1].get("role") == "user"
			):
				stored_messages[-1] = {
					"role": "user",
					"content": history_prompt,
				}

			self._ask_messages = stored_messages + [
				{
					"role": "assistant",
					"content": result or "",
				}
			]

			self.output.AppendText("\n")
			
			# Store session after successful AI interaction
			self.ensure_active_session()
			self.store_session()
			self._refresh_session_controls()

	def _on_stop(self, event):
		if self._busy and self._stop_event is not None:
			self._stop_event.set()
			self.stop_button.Disable()

		self.output.AppendText(
			_("\n\nStop requested...")
		)

###------------------------------------------------------------
class Base:
	"""Editor Base class"""

	###
	def __init__(self, parent, id, title):
		"""Constructor."""

		### copy
		self.parent = parent

		# notebook
		self.read_only = False

		# find param
		self.pos = 0
		self.size = 0

	# def update(self, concret_subject=None):
	# 	""" Update method that manages the embedded editor depending of the selected model in the canvas.
	# 	"""

	# 	state = concret_subject.GetState()
	# 	canvas = state['canvas']
	# 	model = state['model']

	# 	### delete all tab on notebook
	# 	while(self.nb.GetPageCount()):
	# 		self.nb.DeletePage(0)

	# 	### add behavioral code
	# 	self.AddEditPage(model.label, model.python_path)

	# 	### add test file
	# 	if hasattr(model, 'GetTestFile'):
	# 		L = model.GetTestFile()
	# 		for i,s in enumerate(os.path.join(model.model_path, l) for l in L):
	# 			self.AddEditPage(L[i], s)

	# 	self.cb = model

	def CreateMenu(self):
		"""Create the menu"""
		# setting up menubar
		menubar = wx.MenuBar()

		### file sub menu---------------------------------------------------
		file = wx.Menu()

		self.save = wx.MenuItem(file, wx.NewIdRef(), _("&Save\tCtrl+S"), _("Save the file"))
		self.save_as = wx.MenuItem(
			file, wx.NewIdRef(), _("&Save As\tCtrl+S"), _("Save as an other file")
		)
		self.quit = wx.MenuItem(file, wx.NewIdRef(), _("&Quit\tCtrl+Q"), _("Quit the application"))

		self.save.SetBitmap(load_and_resize_image("save.png"))
		self.save_as.SetBitmap(load_and_resize_image("save_as.png"))
		self.quit.SetBitmap(load_and_resize_image("exit.png"))

		items = [self.save, self.save_as, self.quit]

		for item in items:
			file.Append(item)

		### -----------------------------------------------------------------

		### edit sub menu----------------------------------------------------
		edit = wx.Menu()

		self.search = wx.MenuItem(edit, wx.NewIdRef(), _("&Search\tCtrl+F"), _("Search text"))

		self.cut = wx.MenuItem(edit, wx.NewIdRef(), _("&Cut\tCtrl+X"), _("Cut the selection"))
		self.ai = wx.MenuItem(edit, wx.NewIdRef(), _("&AI"), _("Modification by AI"))
		self.copy = wx.MenuItem(edit, wx.NewIdRef(), _("&Copy\tCtrl+C"), _("Copy the selection"))
		self.paste = wx.MenuItem(
			edit, wx.NewIdRef(), _("&Paste\tCtrl+V"), _("Paste text from clipboard")
		)
		delete = wx.MenuItem(edit, wx.NewIdRef(), _("&Delete"), _("Delete the selected text"))
		select = wx.MenuItem(
			edit, wx.NewIdRef(), _("Select &All\tCtrl+A"), _("Select the entire text")
		)
		reindent = wx.MenuItem(edit, wx.NewIdRef(), _("Re-indent\tCtrl+R"), _("re-indent all code"))
		comment = wx.MenuItem(
			edit, wx.NewIdRef(), _("&Comment\tCtrl+D"), _("comment current ligne")
		)
		uncomment = wx.MenuItem(
			edit, wx.NewIdRef(), _("&Uncomment\tCtrl+D"), _("uncomment current ligne")
		)
		# uncomment = wx.MenuItem(edit, wx.NewIdRef(), _('&Uncomment\tCtrl+Shift+D'), _('uncomment current ligne'))

		self.cut.SetBitmap(load_and_resize_image("cut.png"))
		self.ai.SetBitmap(load_and_resize_image("puce_ai.png"))
		self.copy.SetBitmap(load_and_resize_image("copy.png"))
		self.paste.SetBitmap(load_and_resize_image("paste.png"))

		delete.SetBitmap(load_and_resize_image("delete.png"))
		reindent.SetBitmap(load_and_resize_image("re-indent.png"))
		comment.SetBitmap(load_and_resize_image("comment_add.png"))
		uncomment.SetBitmap(load_and_resize_image("comment_remove.png"))

		### Shortcut
		accel_tbl = wx.AcceleratorTable(
			[
				(wx.ACCEL_CTRL, ord("S"), self.save.GetId()),
				(wx.ACCEL_CTRL, ord("X"), self.cut.GetId()),
				(wx.ACCEL_CTRL, ord("C"), self.copy.GetId()),
				(wx.ACCEL_CTRL, ord("V"), self.paste.GetId()),
				(wx.ACCEL_CTRL, ord("D"), comment.GetId()),
				(wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord("D"), uncomment.GetId()),
				(wx.ACCEL_CTRL, ord("F"), self.search.GetId()),
			]
		)
		self.SetAcceleratorTable(accel_tbl)

		edit.Append(self.cut)
		edit.Append(self.copy)
		edit.Append(self.paste)
		edit.Append(reindent)
		edit.Append(comment)
		edit.Append(uncomment)
		edit.Append(self.search)
		edit.AppendSeparator()
		edit.Append(delete)
		edit.AppendSeparator()
		edit.Append(select)
		### -------------------------------------------------------------------

		### view sub menu------------------------------------------------------
		view = wx.Menu()

		showStatusBar = wx.MenuItem(view, wx.NewIdRef(), _("&Statusbar"), _("Show statusBar"))
		self.ai_assistant_item = wx.MenuItem(
			view,
			wx.NewIdRef(),
			_("AI Assistant Panel"),
			_("Show or hide the AI assistant panel"),
			wx.ITEM_CHECK,
		)
		self.experimental_frame_item = wx.MenuItem(
			view,
			wx.NewIdRef(),
			_("Experimental Frame Panel"),
			_("Show or hide the Experimental Frame and simulation result panel"),
			wx.ITEM_CHECK,
		)
		self.clear_ai_sessions_item = wx.MenuItem(
			view,
			wx.NewIdRef(),
			_("Clear AI Sessions"),
			_("Delete the AI assistant sessions stored in the model file"),
		)
		view.Append(showStatusBar)
		view.Append(self.ai_assistant_item)
		view.Append(self.experimental_frame_item)
		view.Append(self.clear_ai_sessions_item)

		### ------------------------------------------------------------------

		### help sub menu-----------------------------------------------------
		help = wx.Menu()

		about = wx.MenuItem(help, wx.NewIdRef(), _("&About\tF1"), _("About editor"))
		about.SetBitmap(load_and_resize_image("info.png"))
		help.Append(about)
		### -------------------------------------------------------------------

		menubar.Append(file, _("&File"))
		menubar.Append(edit, _("&Edit"))
		menubar.Append(view, _("&View"))
		menubar.Append(help, _("&Help"))

		### binding event
		self.Bind(wx.EVT_MENU, self.OnSaveFile, id=self.save.GetId())
		self.Bind(wx.EVT_MENU, self.OnSaveAsFile, id=self.save_as.GetId())
		self.Bind(wx.EVT_MENU, self.QuitApplication, id=self.quit.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnCut, id=self.cut.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnCopy, id=self.copy.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnPaste, id=self.paste.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnReIndent, id=reindent.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnCommentUnComment, id=comment.GetId())
		self.Bind(wx.EVT_MENU, self.OnSearch, id=self.search.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnCommentUnComment, id=uncomment.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnDelete, id=delete.GetId())
		self.Bind(wx.EVT_MENU, self.nb.OnSelectAll, id=select.GetId())
		self.Bind(wx.EVT_MENU, self.ToggleAIAssistantPanel, id=self.ai_assistant_item.GetId())
		self.Bind(
			wx.EVT_MENU,
			self.ToggleExperimentalFramePanel,
			id=self.experimental_frame_item.GetId(),
		)
		self.Bind(wx.EVT_MENU, self.OnClearAISessions, id=self.clear_ai_sessions_item.GetId())
		self.Bind(wx.EVT_MENU, self.ToggleStatusBar, id=showStatusBar.GetId())
		self.Bind(wx.EVT_MENU, self.OnAbout, id=about.GetId())
		self.Bind(wx.EVT_FIND, self.OnFind)
		self.Bind(wx.EVT_FIND_NEXT, self.OnFind)

		return menubar

	def ToggleAIAssistantPanel(self, event):
		panel = getattr(self, "ai_assistant_panel", None)
		splitter = getattr(self, "editor_splitter", None)
		if panel is None or splitter is None:
			return
		if splitter.IsSplit():
			splitter.Unsplit(panel)
			panel.Hide()
			# Persist the session when the panel is hidden
			if getattr(panel, "model_name", None):
				panel.store_session()
		else:
			panel._update_model_controls()
			panel.Show()
			splitter.SetMinimumPaneSize(100)
			splitter.SetSashGravity(0.72)
			height = splitter.GetClientSize().height
			sash_position = max(120, height - 260)
			if not splitter.SplitHorizontally(self.nb, panel, sash_position):
				panel.Hide()
		self.ai_assistant_item.Check(splitter.IsSplit())
		self.Layout()
		if panel.IsShown():
			panel.prompt_input.SetFocus()

	def ToggleExperimentalFramePanel(self, event=None):
		"""Show or hide the Experimental Frame and simulation result panel."""
		panel = getattr(self, "experimental_frame_panel", None)
		splitter = getattr(self, "experimental_frame_splitter", None)
		if panel is None or splitter is None:
			return

		if splitter.IsSplit():
			splitter.Unsplit(panel)
			panel.Hide()
		else:
			panel.activate()
			panel.Show()
			splitter.SetMinimumPaneSize(120)
			splitter.SetSashGravity(0.68)
			height = splitter.GetClientSize().height
			sash_position = max(160, height - 300)
			if not splitter.SplitHorizontally(
				self.editor_splitter, panel, sash_position
			):
				panel.Hide()
		self.experimental_frame_item.Check(splitter.IsSplit())
		self.Layout()

	def OnClearAISessions(self, event):
		"""Delete AI assistant sessions stored in the current .amd/.cmd model."""
		panel = getattr(self, "ai_assistant_panel", None)

		if panel is None:
			return

		archive = panel._get_archive_path()

		if not archive:
			wx.MessageBox(
				_("AI sessions can only be stored in .amd or .cmd model files."),
				_("AI Sessions"),
				wx.OK | wx.ICON_INFORMATION,
			)
			return

		archive_name = os.path.basename(archive)

		answer = wx.MessageBox(
			_("Delete all AI assistant sessions stored in '%s'?") % archive_name,
			_("AI Sessions"),
			wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
		)

		if answer != wx.YES:
			return

		if panel.clear_sessions():
			panel.reset_session_ui()
			wx.MessageBox(
				_("AI assistant sessions deleted from '%s'.") % archive_name,
				_("AI Sessions"),
				wx.OK | wx.ICON_INFORMATION,
			)
		else:
			wx.MessageBox(
				_("Unable to delete the AI assistant sessions from '%s'.")
				% archive_name,
				_("AI Sessions"),
				wx.OK | wx.ICON_ERROR,
			)

	def CreateTB(self, tb=None):
		"""Create tool-bar."""

		if not tb:
			tb = wx.ToolBar(self, wx.NewIdRef(), name="tb", style=wx.TB_HORIZONTAL | wx.NO_BORDER)

		tb.SetToolBitmapSize((16, 16))  # this required for non-standard size buttons on MSW

		ai_help = _(
			"Generative AI based modification"
			if bool(builtins.SELECTED_IA)
			else "Check the AI settings in Preferences"
		)

		if not self.parent:
			self.Bind(
				wx.EVT_TOOL,
				self.OnSaveFile,
				tb.AddTool(
					self.save.GetId(), "", load_and_resize_image("save.png"), shortHelp=_("Save")
				),
			)
			tb.AddSeparator()
			self.Bind(
				wx.EVT_TOOL,
				self.nb.OnCut,
				tb.AddTool(
					self.cut.GetId(), "", load_and_resize_image("cut.png"), shortHelp=_("Cut")
				),
			)
			self.Bind(
				wx.EVT_TOOL,
				self.nb.OnCopy,
				tb.AddTool(
					self.copy.GetId(), "", load_and_resize_image("copy.png"), shortHelp=_("Copy")
				),
			)
			self.Bind(
				wx.EVT_TOOL,
				self.nb.OnPaste,
				tb.AddTool(
					self.paste.GetId(), "", load_and_resize_image("paste.png"), shortHelp=_("Paste")
				),
			)
			tb.AddSeparator()
			self.Bind(
				wx.EVT_TOOL,
				self.OnAiHelp,
				tb.AddTool(
					self.ai.GetId(), "", load_and_resize_image("puce_ai.png"), shortHelp=ai_help
				),
			)
			self.Bind(wx.EVT_TOOL, self.QuitApplication, id=self.quit.GetId())
		else:
			tb.AddTool(
				self.save.GetId(), "", load_and_resize_image("save.png"), shortHelp=_("Save")
			)
			tb.AddTool(self.cut.GetId(), "", load_and_resize_image("cut.png"), shortHelp=_("Cut"))
			tb.AddTool(
				self.copy.GetId(), "", load_and_resize_image("copy.png"), shortHelp=_("Copy")
			)
			tb.AddTool(
				self.paste.GetId(), "", load_and_resize_image("paste.png"), shortHelp=_("Paste")
			)
			tb.AddTool(self.ai.GetId(), "", load_and_resize_image("puce_ai.png"), shortHelp=ai_help)

			self.Bind(wx.EVT_TOOL, self.OnSaveFile, id=self.save.GetId())
			self.Bind(wx.EVT_TOOL, self.nb.OnCut, id=self.cut.GetId())
			self.Bind(wx.EVT_TOOL, self.nb.OnCopy, id=self.copy.GetId())
			self.Bind(wx.EVT_TOOL, self.nb.OnPaste, id=self.paste.GetId())
			self.Bind(wx.EVT_TOOL, self.OnAiHelp, id=self.ai.GetId())

		tb.EnableTool(self.ai.GetId(), bool(builtins.SELECTED_IA))

		tb.Realize()

		return tb

	def DoSearch(self, text):
		"""Search for the given text in the current page of the notebook.  If the text is found, it will be selected and highlighted.  If the text is not found, a message box will be displayed."""

		nb = self.GetNoteBook()
		currentPage = nb.GetCurrentPage()

		self.txt = currentPage.GetValue()
		self.data = wx.FindReplaceData()  # initializes and holds search parameters
		selected_txt = currentPage.GetSelectedText()
		if selected_txt:
			self.data.SetFindString(selected_txt)  # Initialiser le texte de recherche
		self.DoFind(text)

		# sys.stdout.write("DoSearch: %s\n" % text)
		# return true to tell the search ctrl to remember the text
		return True

	def GetNoteBook(self):
		"""Return the NoteBook"""
		return self.nb

	# NOTE: Editor :: __str__		=> String representation of the class
	@classmethod
	def __str__(cls):
		attrs = [
			("read_only", "boolean"),
			("nb", "EditionNotebook"),
			("save", "wx.MenuItem"),
			("toolbar", "wx.Toolbar"),
		]
		class_name = "Editor"
		parent = "wx.Frame, wx.Panel"
		methods = [
			("__init__", "self, parent, id, title"),
			("AddEditPage", "self, title, path"),
			("SetReadOnly", "self, bol"),
			("MakeIcon", "self, img"),
			("ConfigSaving", "self, base_name, dir_name, code"),
			("CheckErrors", "self, base_name, code, new_instance"),
			("SavingErrors", "self, new_instance"),
			("Notification", "self, modify, *args"),
			("GetStatusBar", "self"),
			("ToggleStatusBar", "self, event"),
			("OnChar", "self, event"),
			("OnOpenFile", "self, event"),
			("OnSaveFile", "self, event"),
			("QuitApplication", "self, event"),
			("OnAbout", "self, event"),
		]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)

	# NOTE: Editor :: AddEditPage		=> Add new page
	def AddEditPage(self, title="", path=""):
		self.nb.AddEditPage(title, path)

	### NOTE: Editor :: SetReadOnly 			=> Set the editor read-only
	def SetReadOnly(self, bol):
		self.read_only = bol

	### NOTE: Editor :: MakeIcon 				=> Make icons for the various platforms
	def MakeIcon(self, img):
		"""
		The various platforms have different requirements for the
		icon size...
		"""
		if "wxMSW" in wx.PlatformInfo:
			img = img.Scale(16, 16)
		elif "wxGTK" in wx.PlatformInfo:
			img = img.Scale(22, 22)

		# wxMac can be any size upto 128x128, so leave the source img alone....
		return wx.Icon(img.ConvertToBitmap())

	### NOTE: Editor :: OnOnpenFile 			=> Event OnOpenFile
	def OnOpenFile(self, event):
		"""Open File has been invoked"""
		if self.nb.GetCurrentPage().isModified():
			dlg = wx.MessageDialog(
				self,
				_("Save changes?"),
				_("Code Editor"),
				wx.YES_NO | wx.YES_DEFAULT | wx.CANCEL | wx.ICON_QUESTION,
			)
			val = dlg.ShowModal()
			if val == wx.ID_YES:
				self.OnSaveFile(event)
				self.DoOpenFile()
			elif val == wx.ID_CANCEL:
				dlg.Destroy()
			else:
				self.DoOpenFile()
		else:
			self.DoOpenFile()

	### NOTE: Editor :: OnSaveFile			=> Event when save menu has been clicked
	def OnSaveFile(self, event):
		"""Save menu has been clicked."""
		currentPage = self.nb.GetCurrentPage()
		fn = currentPage.GetFilename()

		if not self.read_only:
			assert fn != ""

			### base and dir name of python file
			base_name = os.path.basename(fn)
			dir_name = os.path.dirname(fn)

			### code text
			code = currentPage.GetValue()
			code = "\n".join(code.splitlines()) + "\n"

			new_instance = self.ConfigSaving(base_name, dir_name, code)

			### there is error in file ?
			currentPage.error_flag = isinstance(new_instance, Exception)

			self.CheckErrors(base_name, code, new_instance)

		else:
			### status bar notification
			self.Notification(False, _(f"{fn} not saved"), _("file in readonly"), "")  # noqa: INT001

		### NOTE: Editor :: OnAiHelp			=> Event when save menu has been clicked

	def OnAiHelp(self, event):
		"""Event handler for AI help menu option."""

		# Vérifier l'IA sélectionnée
		selected_ia = getattr(builtins, "SELECTED_IA", "")

		# Exécuter uniquement si une IA est sélectionnée
		if selected_ia:
			# Récupération de l'éditeur et du texte sélectionné
			nb = self.GetNoteBook()
			editor = nb.GetCurrentPage()
			selection = editor.GetSelection()
			textstring = editor.GetRange(selection[0], selection[1])

			param = builtins.PARAMS_IA
			adapter = AdapterFactory.get_adapter_instance(self, param)

			# Créer le dialogue avec le code sélectionné
			dialog = AIPrompterDialog(self, _("AI Code Editor"), textstring, adapter)
			dialog.Show()

		else:
			wx.MessageBox(
				_("No AI selected. Please select an AI before using AI assistance."),
				"Information",
				wx.OK | wx.ICON_INFORMATION,
			)

	def OnSearch(self, evt):
		"""Search menu has been clicked.  This will open a find dialog to search for text in the current page of the notebook."""
		nb = self.GetNoteBook()
		currentPage = nb.GetCurrentPage()
		self.txt = currentPage.GetValue()
		self.data = wx.FindReplaceData()  # initializes and holds search parameters
		selected_txt = currentPage.GetSelectedText()
		if selected_txt:
			self.data.SetFindString(selected_txt)  # Initialiser le texte de recherche
		self.dlg = wx.FindReplaceDialog(currentPage, self.data, "Find")
		self.dlg.Show()

	def OnFind(self, evt):
		"""Find menu has been clicked.  This will search for the text in the current page of the notebook."""
		findstring = self.data.GetFindString().lower()
		self.DoFind(findstring)

	def DoFind(self, findstring: str) -> None:
		"""Find the given string in the current page of the notebook.  If the string is found, it will be selected and highlighted.  If the string is not found, a message box will be displayed."""
		nb = self.GetNoteBook()
		editor = nb.GetCurrentPage()
		end = editor.GetLastPosition()
		textstring = editor.GetRange(0, end).lower()
		backward = not (self.data.GetFlags() & wx.FR_DOWN)

		if backward:
			start = editor.GetSelection()[0]
			loc = textstring.rfind(findstring, 0, start)
		else:
			start = editor.GetSelection()[1]
			loc = textstring.find(findstring, start)
		if loc == -1 and start != 0:
			# string not found, start at beginning
			if backward:
				start = end
				loc = textstring.rfind(findstring, 0, start)
			else:
				start = 0
				loc = textstring.find(findstring, start)
		if loc == -1:
			dlg = wx.MessageDialog(
				self,
				"Find String Not Found",
				"Find String Not Found in Demo File",
				wx.OK | wx.ICON_INFORMATION,
			)
			dlg.ShowModal()
			dlg.Destroy()

		# if self.finddlg:
		# 	if loc == -1:
		# 		self.finddlg.SetFocus()
		# 		return
		# 	else:
		# 		self.finddlg.Destroy()
		# 		self.finddlg = None

		editor.ShowPosition(loc)
		editor.SetSelection(loc, loc + len(findstring))

	def OnSaveAsFile(self, event):
		"""Save As menu has been clicked."""

		currentPage = self.nb.GetCurrentPage()
		fn = currentPage.GetFilename()

		if not self.read_only:
			assert fn != ""

			dir_name = os.path.dirname(fn)

			msg = "Python files (*.py)|*.py|All files (*)|*"

			wcd = _(msg)
			home = dir_name or DEVSIMPY_PACKAGE_PATH  # type: ignore  # noqa: F821
			save_dlg = wx.FileDialog(
				self,
				message=_("Save file as..."),
				defaultDir=home,
				defaultFile="",
				wildcard=wcd,
				style=wx.SAVE | wx.OVERWRITE_PROMPT,
			)

		if save_dlg.ShowModal() == wx.ID_OK:
			path = os.path.normpath(save_dlg.GetPath())
			# ext = os.path.splitext(path)[-1]
			# file_name = save_dlg.GetFilename()

			### code text
			code = currentPage.GetValue()
			code = "\n".join(code.splitlines()) + "\n"

			### write code in last name saved file
			self.nb.WriteFile(path, code)

	### NOTE: Editor :: ConfigSaving 			=> Configure save vars
	def ConfigSaving(self, base_name, dir_name, code):
		"""Configure saving variables and save the file if no error in code"""

		new_instance = None
		### if force saving when quitting Editor
		if self.nb.force_saving:
			self.nb.DoSaveFile(code)
		else:
			new_instance = getObjectFromString(code)

		return new_instance

	# NOTE: Editor :: CheckErrors 			=> Check errors in files before saving
	def CheckErrors(self, base_name, code, new_instance):
		"""Check errors in files before saving"""
		if not self.nb.GetCurrentPage().ContainError():
			self.nb.DoSaveFile(code)

			### DAM and UAM update which are implemented in string object
			if not base_name.endswith(".py"):
				### canvas and diagram
				canvas = self.parent
				dia = canvas.GetDiagram()

				### current level
				cl = dia.current_level

				### if DAM string is in code
				if "DAM" in code:
					canvas.SetDAM(cl, code)
				else:
					canvas.SetUAM(cl, code)

		### some errors in file
		else:
			sys.stdout.write(f"In checkErrors: {new_instance}")
			self.SavingErrors(new_instance)

	# NOTE: Editor :: SavingErrors			=> Errors treatment
	def SavingErrors(self, new_instance):
		"""perhaps re-indent ?"""

		fn = self.nb.GetCurrentPage().GetFilename()

		output_checking = EditionNotebook.CheckIndent(fn)

		if "indent not equal" in output_checking:
			dial = wx.MessageDialog(
				self,
				_(
					f"Tab problem in {fn}.\n{output_checking} \
				\nYou can try to re-indent it with Edit-> Re-indent sub-menu." # noqa: INT001
				),  
				_("Code Editor"),
				wx.OK | wx.ICON_INFORMATION,
			)
			dial.ShowModal()
		else:
			### status bar notification
			msg = _("Saving Error")

			try:
				self.Notification(True, msg, str(new_instance.args[0]), str(new_instance.args[1]))
			except UnicodeDecodeError:
				self.Notification(
					True,
					msg,
					str(new_instance.args[0]).decode("latin-1").encode("utf-8"),
					str(new_instance.args[1]).decode("latin-1").encode("utf-8"),
				)

	### NOTE: Editor :: Notification 			=> Notify something on the statusbar
	def Notification(self, modify, *args):
		"""Notify event in status bar"""
		self.nb.GetCurrentPage().modify = modify

		if hasattr(self, "statusbar"):
			for i, s in enumerate(args):
				printOnStatusBar(self.statusbar, {i: s})

	### NOTE: Editor :: StatusBar 			=> Create a status bar
	def GetStatusBar(self):
		"""Get the status bar"""
		sb = self.CreateStatusBar()
		sb.SetFieldsCount(3)
		sb.SetStatusWidths([-2, -2, -5])
		return sb

	### NOTE: Editor :: ToggleStatusBar 		=> Event for show or hide status bar
	def ToggleStatusBar(self, event):
		"""Toggle the status bar"""
		if self.statusbar.IsShown():
			self.statusbar.Hide()
		else:
			self.statusbar.Show()

	### NOTE: Editor :: OnChar 				=> Event when a char is typed
	def OnChar(self, event):
		"""Handle character input"""

		self.nb.MarkCurrentPageAsModified()

		event.Skip()

	### NOTE: Editor :: OnOpenFile 			=> Event OnOpenFile
	def OnOpenFile(self, event):  # noqa: F811
		"""Open File has been invoked"""
		if self.nb.GetCurrentPage().isModified():
			dlg = wx.MessageDialog(
				self,
				_("Save changes?"),
				_("Code Editor"),
				wx.YES_NO | wx.YES_DEFAULT | wx.CANCEL | wx.ICON_QUESTION,
			)
			val = dlg.ShowModal()
			if val == wx.ID_YES:
				self.OnSaveFile(event)
				self.DoOpenFile()
			elif val == wx.ID_CANCEL:
				dlg.Destroy()
			else:
				self.DoOpenFile()
		else:
			self.DoOpenFile()

	### NOTE: Editor :: OnSaveFile			=> Event when save menu has been clicked
	def OnSaveFile(self, event):  # noqa: F811
		"""Save menu has been clicked."""
		currentPage = self.nb.GetCurrentPage()

		if not self.read_only:
			assert currentPage.GetFilename() != ""

			### base and dir name of python file
			base_name = os.path.basename(currentPage.GetFilename())
			dir_name = os.path.dirname(currentPage.GetFilename())

			### code text
			code = currentPage.GetValue()
			code = "\n".join(code.splitlines()) + "\n"

			new_instance = self.ConfigSaving(base_name, dir_name, code)

			### there is error in file ?
			currentPage.error_flag = isinstance(new_instance, Exception)

			self.CheckErrors(base_name, code, new_instance)

		else:
			### status bar notification
			self.Notification(
				False, _(f"{currentPage.GetFilename()} not saved"), _("file in readonly") # noqa: INT001
			)  

	### NOTE: Editor :: QuitApplication 		=> Event on quit application
	def QuitApplication(self, event):
		"""Quit application event"""
		# FIXME: Editor :: QuitApplication 		=> Corrupted file saving crash DEVSimPY

		cp = self.nb.GetCurrentPage()
		if cp.modify:
			### if no error
			if not cp.ContainError():
				dlg = wx.MessageDialog(
					self,
					_("Save before Exit?"),
					_("Code Editor"),
					wx.YES_NO | wx.YES_DEFAULT | wx.CANCEL | wx.ICON_QUESTION,
				)
			else:
				dlg = wx.MessageDialog(
					self,
					_(
						"File contain errors.\nDo you want to force saving before exit knowing that the file can be corrupts?"
					),
					_("Code Editor"),
					wx.YES_NO | wx.NO_DEFAULT | wx.CANCEL | wx.ICON_QUESTION,
				)
			val = dlg.ShowModal()
			if val == wx.ID_YES:
				self.nb.force_saving = cp.ContainError()
				self.OnSaveFile(event)
				self.nb.force_saving = False
				if not cp.modify:
					# wx.Exit()
					dlg.Destroy()
			elif val == wx.ID_CANCEL:
				dlg.Destroy()
			else:
				self.Destroy()
		else:
			self.Destroy()

	### NOTE: Editor :: OnAbout 				=> Event when about button is clicked
	def OnAbout(self, event):
		dial = wx.MessageDialog(
			self,
			_("\tPython Code Editor\t\n \tDEVSimPy \t\n"),
			_("About editor"),
			wx.OK | wx.ICON_INFORMATION,
		)
		dial.ShowModal()


### ----------------------------------------------------------------
class EditorPanel(Base, wx.Panel):
	"""Editor class which is a Panel."""

	def __init__(self, parent, id, title):
		"""Constructor."""

		self.parent = parent

		### call constructor and set background color of panel
		wx.Panel.__init__(self, self.parent, id)
		self.SetBackgroundColour(wx.WHITE)

		### Define sizer
		sizer = wx.BoxSizer(wx.VERTICAL)

		### create notebook
		self.experimental_frame_splitter = wx.SplitterWindow(
			self, wx.NewIdRef(), style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH
		)
		self.editor_splitter = wx.SplitterWindow(
			self.experimental_frame_splitter,
			wx.NewIdRef(),
			style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH,
		)
		self.nb = EditionNotebook(self.editor_splitter, wx.NewIdRef(), style=wx.CLIP_CHILDREN)
		self.nb.parent = self
		self.ai_assistant_panel = AIEditorAssistantPanel(self.editor_splitter, editor_host=self)
		self.ai_assistant_panel.Hide()
		self.editor_splitter.Initialize(self.nb)
		self.experimental_frame_panel = ExperimentalFramePanel(
			self.experimental_frame_splitter,
			editor_host=self,
		)
		self.experimental_frame_panel.Hide()
		self.experimental_frame_splitter.Initialize(self.editor_splitter)
		### create juste for the bind of action (save,...) of the toolbar - Warning it must stay here !
		self.menuBar = self.CreateMenu()
		### create toolbar
		self.toolbar = self.CreateTB()
		###recover the statusbar of mainW
		self.statusbar = parent.GetStatusBar()

		### add toolbar and notebook
		sizer.Add(self.toolbar, 0, wx.ALL | wx.ALIGN_LEFT | wx.EXPAND)
		sizer.Add(self.experimental_frame_splitter, 1, wx.EXPAND)

		### set sizer and layout of panel
		self.SetSizer(sizer)
		self.SetAutoLayout(True)

		Base.__init__(self, parent, id, title)
		if getattr(builtins, "PARAMS_IA", {}).get("SHOW_AI_PANEL_ON_STARTUP", False):
			wx.CallAfter(self.ToggleAIAssistantPanel, None)


###------------------------------------------------------------
class EditorFrame(Base, wx.Frame):
	"""Editor class which is a Frame"""

	###
	def __init__(self, parent, id, title):
		"""Constructor."""

		Base.__init__(self, parent, id, title)

		### copy
		self.parent = parent

		### call constructor
		wx.Frame.__init__(
			self,
			self.parent,
			id,
			title,
			size=(800, 500),
			style=wx.DEFAULT_FRAME_STYLE | wx.STAY_ON_TOP,
		)

		### Create notebook
		self.experimental_frame_splitter = wx.SplitterWindow(
			self, wx.NewIdRef(), style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH
		)
		self.editor_splitter = wx.SplitterWindow(
			self.experimental_frame_splitter,
			wx.NewIdRef(),
			style=wx.SP_LIVE_UPDATE | wx.SP_3DSASH,
		)
		self.nb = EditionNotebook(self.editor_splitter, wx.NewIdRef(), style=wx.CLIP_CHILDREN)
		self.nb.parent = self
		self.ai_assistant_panel = AIEditorAssistantPanel(self.editor_splitter, editor_host=self)
		self.ai_assistant_panel.Hide()
		self.editor_splitter.Initialize(self.nb)
		self.experimental_frame_panel = ExperimentalFramePanel(
			self.experimental_frame_splitter,
			editor_host=self,
		)
		self.experimental_frame_panel.Hide()
		self.experimental_frame_splitter.Initialize(self.editor_splitter)

		### create menu, toolbar and statusbar for the frame
		self.menuBar = self.CreateMenu()
		self.SetMenuBar(self.menuBar)
		self.statusbar = self.GetStatusBar()

		### create and set the tool bar
		self.toolbar = self.CreateTB(self.CreateToolBar(wx.TB_HORIZONTAL | wx.NO_BORDER))
		self.SetToolBar(self.toolbar)
		sizer = wx.BoxSizer(wx.VERTICAL)
		sizer.Add(self.experimental_frame_splitter, 1, wx.EXPAND)
		self.SetSizer(sizer)

		### binding
		self.Bind(wx.EVT_CLOSE, self.QuitApplication)

		self.Centre()

		### just for windows
		e = wx.SizeEvent(self.GetSize())
		self.ProcessEvent(e)
		if getattr(builtins, "PARAMS_IA", {}).get("SHOW_AI_PANEL_ON_STARTUP", False):
			wx.CallAfter(self.ToggleAIAssistantPanel, None)


class BlockBase:
	###
	def __init__(self, parent, id, title, block):
		"""Constructor."""

		self.cb = block
		self.parent = parent

		self.setChoices(block)

	def update(self, concret_subject=None):
		"""Update method that manages the embedded editor depending of the selected model in the canvas."""

		state = concret_subject.GetState()
		# canvas = state['canvas']
		model = state["model"]

		### delete all tab on notebook
		### remove pages after the first one before it: this avoids showing an
		### auxiliary page (such as the state machine tab) while its neighbours
		### are deleted, which can crash wxPython in the page visibility handler
		while self.nb.GetPageCount() > 1:
			self.nb.DeletePage(1)
		if self.nb.GetPageCount():
			self.nb.DeletePage(0)

		### add behavioral code
		self.AddEditPage(model.label, model.python_path)

		### add test file
		if hasattr(model, "GetTestFile"):
			L = model.GetTestFile()
			for i, s in enumerate(os.path.join(model.model_path, l) for l in L):
				self.AddEditPage(L[i], s)

		self.cb = model

		### update the combo box items depending on the model
		self.setChoices(model)
		self.combo.Clear()
		self.combo.Set([_("Choose to insert in place")] + self.getChoices())
		self.combo.SetSelection(0)

	def setChoices(self, block):
		### define the choices of combo list for text insert functionality depending on the type of block
		### choices object is ordderd dict to associate handlers
		if block:
			if not block.isCMD():
				self._choices = collections.OrderedDict(
					[
						(_("New init phase"), self.OnInitPhase),
						(_("New peek"), self.OnPeek),
						(_("New all peek"), self.OnAllPeek),
						(_("New poke"), self.OnPoke),
						(_("New hold in state"), self.OnInsertHoldInState),
						(_("New passivate in state"), self.OnInsertPassivateInState),
						(_("New passivate state"), self.OnInsertPassivateState),
						(_("New Phase test"), self.OnInsertPhaseIs),
						(_("New debugger stdout"), self.OnInsertDebug),
						(_("Get state"), self.OnInsertGetState),
						(_("Get phase"), self.OnInsertGetPhase),
						(_("Get sigma"), self.OnInsertGetSigma),
						(_("Get elapsed"), self.OnInsertGetElapsed),
						(_("Get message value"), self.OnInsertGetMsgValue),
						(_("Get message time"), self.OnInsertGetMsgTime),
					]
				)
			else:
				if "PyPDEVS" in builtins.DEFAULT_DEVS_DIRNAME:
					self._choices = collections.OrderedDict(
						[
							(_("New add sub model"), self.OnAddModel),
							(_("New remove sub model"), self.OnRemoveModel),
							(_("New port connection"), self.OnDisConnectPorts),
							(_("New port connection"), self.OnConnectPorts),
							(_("New debugger stdout"), self.OnInsertDebug),
						]
					)
				else:
					self._choices = collections.OrderedDict(
						[(_("New debugger stdout"), self.OnInsertDebug)]
					)
		else:
			self._choices = collections.OrderedDict()

	def getChoices(self):
		"""Return the list of choices for text insert function."""
		return list(self._choices.keys())

	def OnInitPhase(self, *args) -> None:
		"""Insert init Phase instruction."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.initPhase(<status>,<sigma>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnPeek(self, *args) -> None:
		"""Insert the peek statement."""
		sins = list(map(str, list(range(self.cb.input if hasattr(self.cb, "input") else 10))))
		dlg = wx.SingleChoiceDialog(
			self, _("Port number"), _("Which port?"), sins, wx.CHOICEDLG_STYLE
		)
		port = dlg.GetStringSelection() if dlg.ShowModal() == wx.ID_OK else None
		dlg.Destroy()

		if port is not None:
			cp = self.nb.GetCurrentPage()
			cp.AddText("self.peek(self.IPorts[%d], *args)" % int(port))  # noqa: UP031
			self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnPoke(self, *args) -> None:
		"""Insert the poke statement."""
		souts = list(map(str, list(range(self.cb.output if hasattr(self.cb, "output") else 10))))
		dlg = wx.SingleChoiceDialog(
			self, _("Port number"), _("Which port?"), souts, wx.CHOICEDLG_STYLE
		)
		port = dlg.GetStringSelection() if dlg.ShowModal() == wx.ID_OK else None
		dlg.Destroy()

		if port is not None:
			cp = self.nb.GetCurrentPage()
			cp.AddText("return self.poke(self.OPorts[%d], Message(<>, self.timeNext))" % int(port))  # noqa: UP031
			self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnAllPeek(self, *args):
		"""Insert the loop to peek all input ports."""

		txt = """
		for p in self.IPorts:
			msg = self.peek(p, *args)
			if msg:
				v = self.getMsgValue(msg)
		"""
		cp = self.nb.GetCurrentPage()
		cp.AddText(txt)
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnCombo(self, event):
		"""Combobox for the text insert function."""
		choice = event.GetString()
		handler = self._choices[choice]
		### execute the handler
		handler(event)

	###
	def OnInsertPeekPoke(self, event):
		"""Event when insert peek or insert poke button is clicked."""

		### selected submenu
		menubar = self.GetMenuBar()
		label = menubar.GetLabel(event.GetId()).lower()
		sins = None

		if "peek" in label:
			sins = list(map(str, list(range(self.cb.input if hasattr(self.cb, "input") else 10))))
		elif "poke" in label:
			sins = list(map(str, list(range(self.cb.output if hasattr(self.cb, "output") else 10))))
		else:
			sys.stdout.write(_("function not implemented"))

		if sins:
			dlg = wx.SingleChoiceDialog(
				self, _("Port number"), _(" %s on which port?") % label, sins, wx.CHOICEDLG_STYLE
			)
			port = dlg.GetStringSelection() if dlg.ShowModal() == wx.ID_OK else None
			dlg.Destroy()

			if port is not None:
				cp = self.nb.GetCurrentPage()
				if "peek" in label:
					cp.AddText("self.peek(self.IPorts[%d], *args)" % int(port))  # noqa: UP031
				elif "poke" in label:
					cp.AddText(
						"return self.poke(self.OPorts[%d], Message(<>, self.timeNext))" % int(port)  # noqa: UP031
					) 
				self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertInitPhase(self, event):
		"""Insert a sentence to get the init phase (status and sigma)"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.initPhase(<status>,<sigma>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertSetState(self, event):
		"""Insert a sentence to set the state (status and sigma)"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.setState({'status':'<phase>', 'sigma':<time>})")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertSetStatus(self, event):
		"""Insert a sentence to set the status of the state"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.setStatus('<phase>')")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertSetSigma(self, event):
		"""Insert a sentence to set the sigma of the state"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.setSigma(<time>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertGetState(self, event):
		"""Insert a sentence to get the state object."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getState()")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertGetPhase(self, event):
		"""Insert a sentence to get the status."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getPhase()")
		self.Notification(True, _("%s modified") % os.path.basename(cp.GetFilename()), "", "")

	def OnInsertGetStatus(self, event):
		"""Insert a sentence to get the status."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getStatus()")
		self.Notification(True, _("%s modified") % os.path.basename(cp.GetFilename()), "", "")

	def OnInsertGetSigma(self, event):
		"""Insert a sentence to get the sigma value."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getSigma()")
		self.Notification(True, _("%s modified") % os.path.basename(cp.GetFilename()), "", "")

	def OnInsertGetPortId(self, event):
		"""Insert a sentence to get the port ID."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getPortId(<port>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertGetMsgValue(self, event):
		"""Insert a sentence to get the message value."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getMsgValue(<msg>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	def OnInsertGetMsgTime(self, event):
		"""Insert a sentence to get the message time."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getMsgTime(<msg>)")
		self.Notification(True, _("%s modified") % os.path.basename(cp.GetFilename()), "", "")

	def OnInsertGetElapsed(self, event):
		"""Insert a sentence to get the elapsed time."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.getElapsed()")
		self.Notification(True, _("%s modified") % os.path.basename(cp.GetFilename()), "", "")

	###
	def OnInsertHoldInState(self, event):
		"""Insert a sentence to change the state."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.holdIn('<phase>',<sigma>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def OnInsertPhaseIs(self, event):
		"""Insert a sentence to test the phase."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.phaseIs('<phase>')")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def OnInsertPassivateInState(self, event):
		"""Insert a sentence to change the state."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.passivateIn('<phase>')")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def OnInsertPassivateState(self, event):
		"""Insert a sentence to change the state."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.passivate()")
		self.Notification(True, _("{} modified".format(os.path.basename(cp.GetFilename()))), "", "")  # noqa: INT002, UP032

	###
	def OnInsertDebug(self, event):
		"""Insert a sentence to invoke the debugger function that trace message into the log of model."""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.debugger('<message>')")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def OnAddModel(self, event):
		"""Insert a sentence to add sub model to coupled model"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.addSubModel(<model>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def OnRemoveModel(self, event):
		"""Insert a sentence to remove model from coupled model"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.removeSubModel(<model>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def OnConnectPorts(self, event):
		"""Insert a sentence to connect the port p1 to the port p2"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.connectPorts(<p1>,<p2>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def OnDisConnectPorts(self, event):
		"""Insert a sentence to disconnect the port p1 form the port p2"""
		cp = self.nb.GetCurrentPage()
		cp.AddText("self.disconnectPorts(<p1>,<p2>)")
		self.Notification(True, _(f"{os.path.basename(cp.GetFilename())} modified"), "", "")  # noqa: INT001

	###
	def ConfigSaving(self, base_name, dir_name, code):
		"""Saving method."""

		new_instance = None

		### if force saving when quitting Editor
		if self.nb.force_saving:
			self.nb.DoSaveFile(code)
		else:
			### get new instance from text loaded in Editor
			if not base_name.endswith("plugins.py"):
				new_instance = getObjectFromString(code)

			### typical plugins python file
			else:
				new_instance = isError(code) or None

		return new_instance

	###
	def UpdateArgs(self, new_args):
		"""Update the args or constructor class from new_args."""

		### update args (behavioral attributes) before saving
		if isinstance(new_args, dict):
			### add new attributes
			for key, val in list(new_args.items()):
				if key not in self.cb.args:
					self.cb.args[key] = val

			### del old attributes
			for key, val in list(self.cb.args.items()):
				if key not in new_args:
					del self.cb.args[key]

		else:
			### status bar notification
			self.Notification(False, _("args not updated"), "", "")

	###
	def CheckErrors(self, base_name, code, new_instance):
		"""Check errors in files before saving"""

		if not self.nb.GetCurrentPage().ContainError():
			### if some simulation is running
			on_simulation_flag = True in [
				_("Simulator") in thread.getName()
				and (thread.isAlive() if hasattr(thread, "isAlive") else thread.is_alive())
				for thread in threading.enumerate()[1:]
			]

			new_class = new_instance.__class__

			if new_instance:
				import Components

				new_args = Components.GetArgs(new_class)
				self.UpdateArgs(new_args)
			### user would change the behavior during a simulation without saving
			if on_simulation_flag and new_instance is not bool:
				# assert self.cb.getDEVSModel() is not None, _("Close Simulation Diag!")

				self.cb.setDEVSClassModel(new_class)

				if base_name.split(".")[1] == "py":
					self.nb.DoSaveFile(code)
				else:
					### status bar notification
					self.Notification(
						False,
						_("File not saved during simulation"),
						_("New class from %s") % (new_class),
					)
			### save file
			else:
				self.nb.DoSaveFile(code)

		### some errors in file
		else:
			self.SavingErrors(new_instance)

	###
	def UpdateModule(self):
		"""Reloading associated module and devs model."""

		### re importation du module de la classe avec verification des erreurs éventuelles dans le code
		if hasattr(self.cb, "model_path") and zipfile.is_zipfile(self.cb.model_path):
			module_name = self.cb.model_path
		# recuperation du module correspondant à la classe
		else:
			module_name = path_to_module(self.cb.python_path)

		info = ReloadModule.recompile(module_name)

		cp = self.nb.GetCurrentPage()
		cp.error_flag = isinstance(info, (Exception, str))

		if cp.error_flag:
			wx.MessageBox(
				_("Error saving file:\n%s") % str(info),
				"UpdateModule method",
				wx.OK | wx.ICON_ERROR,
			)
		else:
			import Components

			classe = Components.GetClass(cp.GetFilename())

			if not isinstance(classe, Exception):
				### for plugins.py file, i is not a class !
				if inspect.isclass(classe):
					# get behavioral attribute from python file through constructor class
					# args must have default value in the constructor
					new_args = Components.GetArgs(classe)

					self.UpdateArgs(new_args)

					# code update if it was modified during the simulation (out of constructor code,
					# because we don't re-instanciated the devs model but only change the class reference)
					devs = self.cb.getDEVSModel()
					if devs is not None:
						self.cb.setDEVSClassModel(classe)
						self.cb.setBlock(devs)
			else:
				wx.MessageBox(
					_("Error trying to give class: %s\n") % str(classe),
					"GetClass Function",
					wx.OK | wx.ICON_ERROR,
				)

	###
	@classmethod
	def __str__(cls):
		"""Return a string representation of the BlockEditor class, including its attributes and methods."""
		attrs = [("cb", "Block")]
		class_name = "BlockEditor"
		parent = "Editor"
		methods = [
			("__init__", "self, parent, ID, title"),
			("ConfigureGUI", "self"),
			("ConfigSaving", "self, base_name, dir_name, code"),
			("CheckErrors", "self, base_name, code, new_instance"),
			("UpdateModule", "self"),
			("OnInsertPeekPoke", "self, event"),
			("OnInsertHoldInState", "self, event"),
		]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)


### CodeBlock editor with special submenu---------------------------
class BlockEditorFrame(BlockBase, EditorFrame):
	"""Block Editor class which inherit of Editor class"""

	###
	def __init__(self, parent, id, title, block):
		"""Constructor"""

		EditorFrame.__init__(self, parent, id, title)
		BlockBase.__init__(self, parent, id, title, block)

		# Icon
		icon_bitmap = load_and_resize_image("py_file.png")
		if icon_bitmap and icon_bitmap.IsOk():
			icon = wx.Icon()
			icon.CopyFromBitmap(icon_bitmap)
			self.SetIcon(icon)

		self.ConfigureGUI()

	###
	def ConfigureGUI(self):
		"""Configure the GUI of the BlockEditorFrame, including menus, toolbars, and event bindings."""

		### insert sub menu-------------------------------------------------
		insert = wx.Menu()

		### sub sub menus
		get_submenu = wx.Menu()
		set_submenu = wx.Menu()
		new_submenu = wx.Menu()

		if not self.cb.isCMD():
			### New items
			peek = wx.MenuItem(new_submenu, wx.NewIdRef(), _("Peek"), _("Generate new peek code"))
			poke = wx.MenuItem(new_submenu, wx.NewIdRef(), _("Poke"), _("Generate new poke code"))
			holdInState = wx.MenuItem(
				new_submenu,
				wx.NewIdRef(),
				_("Hold in state"),
				_("Generate new hold in state code self.holdIn(...)"),
			)
			phaseIs = wx.MenuItem(
				new_submenu,
				wx.NewIdRef(),
				_("PhaseIs test"),
				_("Generate phase test code self.phaseIs(...)"),
			)
			passivateInState = wx.MenuItem(
				new_submenu,
				wx.NewIdRef(),
				_("Passivate in state"),
				_("Generate new passivate in state code self.passivateIn(...)"),
			)
			passivateState = wx.MenuItem(
				new_submenu,
				wx.NewIdRef(),
				_("Passivate state"),
				_("Generate new passivate state code self.passivate(...)"),
			)

			### getter items
			getPortId = wx.MenuItem(
				get_submenu,
				wx.NewIdRef(),
				_("Port Id"),
				_("Get the port ID from port instance (self.getPortId(port)->int)"),
			)
			getMsgValue = wx.MenuItem(
				get_submenu,
				wx.NewIdRef(),
				_("Message value"),
				_("Get message value (self.getMsgValue(msg)->Object)"),
			)
			getMsgTime = wx.MenuItem(
				get_submenu,
				wx.NewIdRef(),
				_("Message time"),
				_("Get message time (self.getMsgTime(msg)->Object)"),
			)
			getSigma = wx.MenuItem(
				get_submenu,
				wx.NewIdRef(),
				_("Sigma value"),
				_("Get sigma value (self.getSigma()->float)"),
			)
			getStatus = wx.MenuItem(
				get_submenu,
				wx.NewIdRef(),
				_("Status value"),
				_("Get status value (self.getStatus()->str)"),
			)
			getState = wx.MenuItem(
				get_submenu,
				wx.NewIdRef(),
				_("State object"),
				_("Get state object (self.getState()->dict)"),
			)
			getElapsed = wx.MenuItem(
				get_submenu,
				wx.NewIdRef(),
				_("Elapsed time"),
				_("Get the elapsed time (self.elapsed)"),
			)

			### setter items
			setInitPhase = wx.MenuItem(
				set_submenu,
				wx.NewIdRef(),
				_("Init phase"),
				_("Set the phase (self.getInitPhase())"),
			)
			setStatus = wx.MenuItem(
				set_submenu,
				wx.NewIdRef(),
				_("Status value"),
				_("Set status value (self.setStatus('IDLE'))"),
			)
			setState = wx.MenuItem(
				set_submenu,
				wx.NewIdRef(),
				_("State object"),
				_("Set state object (self.setState({'status':'IDLE', 'sigma':0.0}))"),
			)
			setSigma = wx.MenuItem(
				set_submenu,
				wx.NewIdRef(),
				_("Sigma value"),
				_("Set sigma value (self.setSigma(0.0))"),
			)

			peek.SetBitmap(load_and_resize_image("peek.png"))
			poke.SetBitmap(load_and_resize_image("poke.png"))
			# getPortId.SetBitmap()
			# getMsgValue.SetBitmap()
			# getMsgTime.SetBitmap()
			# setInitPhase.SetBitmap()
			# getSigma.SetBitmap()
			# getStatus.SetBitmap()
			# getState.SetBitmap()
			# holdInState.SetBitmap()
			# phaseIs.SetBitmap()
			# passivateInState.SetBitmap()
			# passivateState.SetBitmap()

			new_submenu.Append(peek)
			new_submenu.Append(poke)
			new_submenu.AppendSeparator()
			new_submenu.Append(holdInState)
			new_submenu.Append(phaseIs)
			new_submenu.Append(passivateInState)
			new_submenu.Append(passivateState)
			new_submenu.AppendSeparator()

			set_submenu.Append(setInitPhase)
			set_submenu.Append(setStatus)
			set_submenu.Append(setState)
			set_submenu.Append(setSigma)

			get_submenu.Append(getState)
			get_submenu.Append(getSigma)
			get_submenu.Append(getStatus)
			get_submenu.Append(getPortId)
			get_submenu.Append(getMsgValue)
			get_submenu.Append(getMsgTime)
			get_submenu.Append(getElapsed)

		debug = wx.MenuItem(
			new_submenu,
			wx.NewIdRef(),
			_("Debugger"),
			_("Generate new debugger code (print into the log of model)"),
		)
		debug.SetBitmap(load_and_resize_image("debugger.png"))
		new_submenu.Append(debug)

		menu = self.GetMenuBar().GetMenu(1)
		menu.Prepend(wx.NewIdRef(), _("Insert"), insert)
		insert.Append(wx.NewIdRef(), _("New"), new_submenu)
		insert.Append(wx.NewIdRef(), _("Set"), set_submenu)
		insert.Append(wx.NewIdRef(), _("Get"), get_submenu)

		### -------------------------------------------------------------------

		### insert new icon in toolbar (icon are not available in embeded editor (Show menu)
		tb = self.GetToolBar()

		# tb.AddSeparator()
		tb.InsertSeparator(tb.GetToolsCount())

		# ### combo to insert tips text
		cbID = wx.NewIdRef()
		tb.AddControl(
			wx.ComboBox(
				tb,
				cbID,
				_("Choose to insert in place"),
				choices=self.getChoices(),
				size=(160, -1),
				style=wx.CB_DROPDOWN,
			)
		)

		# ### search text box
		tb.AddStretchableSpace()
		finddlg = TestSearchCtrl(tb, size=(150, -1), doSearch=self.DoSearch)
		tb.AddControl(finddlg)

		tb.Realize()

		if not self.cb.isCMD():
			self.Bind(wx.EVT_MENU, self.OnInsertPeekPoke, id=peek.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertPeekPoke, id=poke.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertHoldInState, id=holdInState.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertPhaseIs, id=phaseIs.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertPassivateInState, id=passivateInState.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertPassivateState, id=passivateState.GetId())

			self.Bind(wx.EVT_MENU, self.OnInsertGetState, id=getState.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertGetStatus, id=getStatus.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertGetSigma, id=getSigma.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertGetPortId, id=getPortId.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertGetMsgValue, id=getMsgValue.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertGetMsgTime, id=getMsgTime.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertGetElapsed, id=getElapsed.GetId())

			self.Bind(wx.EVT_MENU, self.OnInsertInitPhase, id=setInitPhase.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertSetState, id=setState.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertSetSigma, id=setSigma.GetId())
			self.Bind(wx.EVT_MENU, self.OnInsertSetStatus, id=setStatus.GetId())

		self.Bind(wx.EVT_COMBOBOX, self.OnCombo, id=cbID)
		self.Bind(wx.EVT_MENU, self.OnInsertDebug, id=debug.GetId())
		self.Bind(wx.EVT_CLOSE, self.OnClose)

	def OnClose(self, event):
		"""Handle the close event for the BlockEditorFrame, saving the cursor position and quitting the application."""

		### save the postion of the cursor in the block
		page = self.nb.GetCurrentPage()
		pos = page.GetCurrentPos()
		self.cb.last_cursor_pos = page.LineFromPosition(pos)

		### Quit the editor
		self.QuitApplication(event)


class BlockEditorPanel(BlockBase, EditorPanel):
	"""Block Editor class which inherit of Editor class"""

	###
	def __init__(self, parent, id, title, block):
		"""Constructor"""

		EditorPanel.__init__(self, parent, id, title)
		BlockBase.__init__(self, parent, id, title, block)

		self.ConfigureTB()

	def ConfigureTB(self):
		"""Configure the toolbar of the BlockEditorPanel, including adding controls and binding events."""
		id = [wx.NewIdRef()] * 4
		self.toolbar.InsertSeparator(self.toolbar.GetToolsCount())

		### combo to insert tips text
		cbID = wx.NewIdRef()
		self.combo = wx.ComboBox(
			self.toolbar,
			cbID,
			_("Choose to insert in place"),
			choices=self.getChoices(),
			size=(160, -1),
			style=wx.CB_DROPDOWN,
		)

		self.toolbar.AddControl(self.combo)

		### search text box
		self.toolbar.AddStretchableSpace()
		self.finddlg = TestSearchCtrl(self.toolbar, size=(150, -1), doSearch=self.DoSearch)
		self.toolbar.AddControl(self.finddlg)

		self.toolbar.Realize()

		self.Bind(wx.EVT_MENU, self.OnInsertPeekPoke, id=id[0])
		self.Bind(wx.EVT_MENU, self.OnInsertPeekPoke, id=id[1])
		self.Bind(wx.EVT_MENU, self.OnInsertHoldInState, id=id[2])
		self.Bind(wx.EVT_MENU, self.OnInsertDebug, id=id[3])

		self.Bind(wx.EVT_COMBOBOX, self.OnCombo, id=cbID)


### factory function for BlockEditor
def BlockEditor(*args):
	parent = args[0]
	if not parent:
		return BlockEditorFrame(*args)
	else:
		return BlockEditorPanel(*args)


### Edition of any files with notebook------------------------------
# NOTE: TestEditor << Editor :: Specific editor for tests files
class TestEditor(EditorFrame):
	"""Test Editor class wich inherit of Editor class"""

	# NOTE: TestEditor :: contructor 		=> __init__(self, parent, id, title, feature_path, steps_path)
	def __init__(self, parent, id, title):
		"""Constructor."""

		EditorFrame.__init__(self, parent, id, title)

		if not parent:
			icon_bitmap = load_and_resize_image("iconDEVSimPy.png")
			icon = wx.Icon()
			icon.CopyFromBitmap(icon_bitmap)
			self.SetIcon(icon)

			self.ConfigureGUI()

	# NOTE: TestEditor :: __str__		=> String representation of the class
	@classmethod
	def __str__(cls):
		"""Return a string representation of the TestEditor class, including its attributes and methods."""
		attrs = []
		class_name = "TestEditor"
		parent = "Editor"
		methods = [
			("__init__", "self, parent, id, title, feature_path, steps_path"),
			("ConfigureGUI", "self"),
			("OnFeatureSkeleton", "self, event"),
			("OnStepsSkeleton", "self, event"),
			("OnHeaderGeneration", "self, event"),
		]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)

	# NOTE: TestEditor :: ConfigureGUI 		=> Configure the interface for tests edition
	def ConfigureGUI(self):
		"""Configure the GUI of the TestEditor, including menus, toolbars, and event bindings."""
		### insert sub menu-------------------------------------------------
		insert = wx.Menu()

		feature = wx.MenuItem(
			insert, wx.NewIdRef(), _("Feature skeleton"), _("Generate feature skeleton")
		)
		steps = wx.MenuItem(
			insert, wx.NewIdRef(), _("Steps skeleton"), _("Generate steps skeleton")
		)
		env_header = wx.MenuItem(
			insert,
			wx.NewIdRef(),
			_("Environment header generation"),
			_("Generate environment header"),
		)
		env_gen_def = wx.MenuItem(
			insert,
			wx.NewIdRef(),
			_("Environment methods generation"),
			_("Generate minimal methods for environment"),
		)
		# env_spec_def = wx.MenuItem(insert, wx.NewIdRef(), _('Specific environment methods generation'), _('Generate minimal methods for specific environment'))

		insert.Append(feature)
		insert.Append(steps)
		insert.Append(env_header)
		insert.Append(env_gen_def)
		# insert.Append(env_spec_def)

		menu = self.GetMenuBar().GetMenu(1)
		menu.Prepend(wx.NewIdRef(), _("Insert"), insert)

		### ----------------------------------------------------------------

		### Bind all new event----------------------------------------------
		self.Bind(wx.EVT_MENU, self.OnFeatureSkeleton, id=feature.GetId())
		self.Bind(wx.EVT_MENU, self.OnStepsSkeleton, id=steps.GetId())
		self.Bind(wx.EVT_MENU, self.OnHeaderGeneration, id=env_header.GetId())
		self.Bind(wx.EVT_MENU, self.OnEnvDefGeneration, id=env_gen_def.GetId())
		# self.Bind(wx.EVT_MENU, self.OnSpecEnvDefGeneration, id=env_spec_def.GetId())

	### ----------------------------------------------------------------

	# NOTE: TestEditor :: OnFeatureSkeleton => Event when insert feature skeleton button is clicked
	def OnFeatureSkeleton(self, event):
		FEATURE_SKELETON = "Feature: # Feature description\n\tScenario: # Scenario description\n\t\tGiven # Context\n\t\tWhen # Event\n\t\tThen # Assertions"
		self.nb.GetCurrentPage().AddText(FEATURE_SKELETON)

	# NOTE: TestEditor :: OnStepsSkeleton 	=> Event when insert steps skeleton button is clicked
	def OnStepsSkeleton(self, event):
		STEP_FUNCTION = "def step(context):\n\tpass\n"
		STEPS_SKELETON = (
			"from behave import *\n\n@given('your given text')\n"
			+ STEP_FUNCTION
			+ "\n@when('your event text')\n"
			+ STEP_FUNCTION
			+ "\n@then('yout assertions text')\n"
			+ STEP_FUNCTION
		)
		self.nb.GetCurrentPage().AddText(STEPS_SKELETON)

	# NOTE: TestEditor :: OnHeaderGeneration		=> note
	def OnHeaderGeneration(self, event):
		a=DEVSIMPY_PACKAGE_PATH  # type: ignore  # noqa: F821
		HEADER = f"""
import os\nimport builtins\nimport sys\nimport pickle\nfrom tempfile import gettempdir\nABS_PATH = '{a}'\nsys.path.append(ABS_PATH) 
builtins.__dict__['DEVSIMPY_PACKAGE_PATH'] = ABS_PATH\nbuiltins.__dict__['DOMAIN_PATH'] = os.path.join(ABS_PATH, 'Domain')
builtins.__dict__['GUI_FLAG'] = True\n\nsys.path.append(os.path.join(gettempdir(), "AtomicDEVS"))\n\nmodels = {{}}
"""  
		self.nb.GetCurrentPage().AddText(HEADER)

	# NOTE: TestEditor :: OnGenEnvDefGeneration		=> note
	def OnEnvDefGeneration(self, event):
		GEN_ENV_DEF = r"""import re\n
# NOTE: environment.py :: addModel		=> note
def loadModel():\n\tglobal models\n\tfiles = [os.path.join(gettempdir(), f) for f in os.listdir(gettempdir()) if re.match('^AtomicModel_.*\.{1}serial$', f)]\n\tfor f in files:\n\t\tm = pickle.load(open(f, "rb"))
\t\tif not m.blockModel.label in models.keys():\n\t\t\tmodels[m.blockModel.label] = m\n
def before_all(context):\n\tglobal models\n\tloadModel()\n\tcontext.models = models\n
"""
		self.nb.GetCurrentPage().AddText(GEN_ENV_DEF)

	# NOTE: TestEditor :: OnEnvironmentSkeleton		=> note


# 	def OnSpecEnvDefGeneration(self, event):
# 		SPEC_ENV_DEF = """
# # NOTE: environment.py :: addModel		=> note
# def loadModel():\n\tglobal models\n\tm = pickle.load(open(os.path.join(gettempdir(), "AtomicModel_'your_model_label'.serial"), "rb"))\n\tif not m.blockModel.label in models.keys():\n\t\tmodels[m.blockModel.label] = m\n
# \ndef before_all(context):\n\tglobal models\n\tloadModel()\n\tcontext.models = models\n
# """
# 		self.nb.GetCurrentPage().AddTextUTF8(SPEC_ENV_DEF)


### ----------------------------------------------------------------
### NOTE: GeneralEditor << Editor :: Editor for simple files like text files
class GeneralEditor(EditorFrame):
	"""General Editor class which inherit of Editor class"""

	### NOTE: GeneralEditor :: constructor 	=> __init__(self, parent, id, title)
	def __init__(self, parent, id, title):
		"""Constructor."""

		### call constructor of parent
		EditorFrame.__init__(self, parent, id, title)

		self.title = title

		### if not parent, we configure a frame
		if not parent:
			icon_bitmap = load_and_resize_image("iconDEVSimPy.png")
			icon = wx.Icon()
			icon.CopyFromBitmap(icon_bitmap)
			self.SetIcon(icon)
			self.ConfigureGUI()

	# NOTE: GeneralEditor :: __str__		=> String representation of the class
	@classmethod
	def __str__(cls):
		"""Return a string representation of the GeneralEditor class, including its attributes and methods."""
		attrs = []
		class_name = "GeneralEditor"
		parent = "Editor"
		methods = [
			("__init__", "self, parent, id, title"),
			("ConfigureGUI", "self"),
			("OnAddPage", "self, event"),
			("OnClosePage", "self, event"),
		]
		return "\n--------------------------------------------------\
		\n\tClass :\t\t{}\n\n\tInherit from :\t{}\n\n\tAttributes :\t{}\n\n\tMethods :\t{}\n".format(
			class_name,
			parent,
			"\n\t\t\t".join([attr + "\t:: " + typ for attr, typ in attrs]),
			"\n\t\t\t".join([method + "\tparams :: " + params for method, params in methods]),
		)

	### NOTE: GeneralEditor :: ConfigureGUI 	=> Configure the interface by default
	def ConfigureGUI(self):
		"""Configure the GUI of the GeneralEditor, including menus, toolbars, and event bindings."""

		### AddPage button in toolbar---------------------------------------
		filemenu = self.GetMenuBar().GetMenu(0)
		add = wx.MenuItem(filemenu, wx.NewIdRef(), _("&Add"), _("Add new page"))
		close = wx.MenuItem(filemenu, wx.NewIdRef(), _("&Close"), _("Close current page"))
		### ----------------------------------------------------------------
		### Construct new toolbar-------------------------------------------
		self.toolbar.AddSeparator()
		### ----------------------------------------------------------------
		### Bind all new event----------------------------------------------
		self.Bind(
			wx.EVT_TOOL,
			self.OnAddPage,
			self.toolbar.AddTool(
				add.GetId(), "", load_and_resize_image("new.png"), shortHelp=_("Add")
			),
		)
		self.Bind(
			wx.EVT_TOOL,
			self.OnClosePage,
			self.toolbar.AddTool(
				close.GetId(), "", load_and_resize_image("close.png"), shortHelp=_("Close")
			),
		)
		### ----------------------------------------------------------------
		self.toolbar.Realize()

	### NOTE: GeneralEditor :: OnAddPage 		=> Event when Add page button is clicked
	def OnAddPage(self, event):
		"""Add page to the notebook"""

		self.nb.AddEditPage(_("New File"), "")

	### NOTE: GeneralEditor :: OnClosePage 	=> Event when close page button is clicked
	def OnClosePage(self, event):
		"""Close button has been invoked"""

		if self.nb.GetPageCount() > 1:
			id = self.nb.GetSelection()
			page = self.nb.GetPage(id)

			if page.IsModified():
				dlg = wx.MessageDialog(
					self,
					_("%s\nSave changes to the current diagram?") % (self.title),
					_("Save"),
					wx.YES_NO | wx.YES_DEFAULT | wx.CANCEL | wx.ICON_QUESTION,
				)
				val = dlg.ShowModal()
				if val == wx.ID_YES:
					self.OnSaveFile(event)
				elif val == wx.ID_NO:
					self.nb.OnClosePage(event, id)
				else:
					dlg.Destroy()
					return False

				dlg.Destroy()

			else:
				self.nb.OnClosePage(event, id)

		return True
