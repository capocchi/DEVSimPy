# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# LibraryTree.py ---
#                     --------------------------------
#                        Copyright (c) 2013
#                       Laurent CAPOCCHI
#                      University of Corsica
#                     --------------------------------
# Version 1.0                                        last modified: 10/11/2013
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

import wx
import os
import sys
import http.client
import zipfile
import importlib
import shutil

import inspect

import Container
import Menu

from Utilities import (
	getPYFileListFromInit,
	path_to_module,
	printOnStatusBar,
	load_and_resize_image,
	NotificationMessage,
	install_and_import,
	module_list,
	getFilePathInfo,
	getTopLevelWindow,
)
from Decorators import BuzyCursorNotification
from Components import BlockFactory, DEVSComponent, GetClass, PyComponent, GenericComponent
from ZipManager import Zip, getPythonModelFileName
from ReloadModule import recompile
from ImportLibrary import DeleteBox, ImportLibrary
from Complexity import GetMacCabeMetric
from ExperimentalFramePreviewGUI import (
	ExperimentalFramePreviewFrame,
	experimental_frame_component_names as _experimental_frame_component_names,
)

from pubsub import pub

_ = wx.GetTranslation

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GLOBAL VARIABLES AND FUNCTIONS
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


###
def Rename(filename, new_label):
	"""Do the rename of the filename with new_label."""

	### if pure python file
	if filename.endswith(".py"):
		cls = PyComponent
	### if .amd or .cmd file
	elif zipfile.is_zipfile(filename):
		cls = GenericComponent
	else:
		cls = None

	### if cls (.py, .cmd or .amd) and Rename is ok, we updateAll lib
	return cls and cls.Rename(filename, new_label)


### -----------------------------------------------------------------------
### Library Experimental Frame helpers
### -----------------------------------------------------------------------
def read_library_experimental_frame(archive_path):
	"""Return the valid Experimental Frame metadata stored in an `.amd` archive."""
	path = str(archive_path or "")

	if not path.lower().endswith(".amd") or not zipfile.is_zipfile(path):
		return None

	try:
		import AtomicModelValidator as validator

		metadata = validator.read_experimental_frame_metadata(path)

		if not metadata or not validator.experimental_frame_components_valid(
			metadata.get("ef_components")
		):
			return None

		return metadata
	except Exception:
		return None


def experimental_frame_model_info(archive_path, metadata):
	"""Return the model description used to rebuild a library Experimental Frame."""
	metadata = metadata if isinstance(metadata, dict) else {}
	archive = str(archive_path or "")
	label = (
		os.path.splitext(os.path.basename(archive))[0].strip()
		or str(metadata.get("model_label") or "").strip()
	)

	try:
		entry = getPythonModelFileName(archive) or f"{label}.py"
	except Exception:
		entry = f"{label}.py"

	model_info = {
		"label": label,
		"python_path": os.path.join(archive, entry),
		"archive": archive,
		"inputs": int(metadata.get("inputs", 0) or 0),
		"outputs": int(metadata.get("outputs", 0) or 0),
		"args": {},
	}
	model_class = str(metadata.get("model_class") or "").strip()

	if model_class:
		model_info["class_name"] = model_class

	return model_info


def build_library_experimental_frame(archive_path, metadata=None):
	"""Return the structure of the Experimental Frame stored in an `.amd` archive."""
	metadata = metadata if isinstance(metadata, dict) else read_library_experimental_frame(
		archive_path
	)

	if not metadata:
		return None

	try:
		import AtomicModelValidator as validator

		model_info = experimental_frame_model_info(archive_path, metadata)

		return validator.build_experimental_frame_structure(
			model_info, metadata.get("ef_components")
		)
	except Exception:
		return None


def experimental_frame_hover_text(metadata):
	"""Return a concise Experimental Frame description for model tooltips."""
	if not isinstance(metadata, dict):
		return ""

	origin = _("AI-generated") if metadata.get("used_ai") else _("deterministic")
	text = _("Experimental Frame: stored (%s)") % origin
	duration = metadata.get("duration")

	if duration is not None:
		try:
			text += _(" - duration %s s") % f"{float(duration):g}"
		except (TypeError, ValueError):
			pass

	components = metadata.get("ef_components")

	if isinstance(components, dict) and components:
		names = [
			name for name in _experimental_frame_component_names() if name in components
		]
		names.extend(
			str(name) for name in components if str(name) not in names and name
		)

		if names:
			text += "\n" + _("EF components: %s") % ", ".join(names)

	return text


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# CLASS DEFIINTION
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


class LibraryTree(wx.TreeCtrl):
	"""Class of libraries tree of DEVSimPy model and Python files.

	EXT_LIB_FILE = tuple of considered DEVSimPy file extention.
	EXT_LIB_PYTHON_FLAG = flag to used model from Python file instanciation.
	EXCLUDE_DOMAIN = List of exclude directory
	"""

	### type of considered files
	EXT_LIB_FILE = (".cmd", ".amd")
	### if True, Python files are visible in the tree
	EXT_LIB_PYTHON_FLAG = True
	### exclude rep from Domain
	EXCLUDE_DOMAIN = ["Basic", ".svn"]  # noqa: RUF012
	### To sort models depending on their maccabe metric else is aphabetic
	COMPARE_BY_MACABE_METRIC = False

	###
	def __init__(self, *args, **kwargs):
		"""Constructor."""

		super().__init__(*args, **kwargs)

		### association between path (key) and tree item (value)
		self.ItemDico = {}

		### store metrics data
		self.MetricDico = {}

		### Experimental Frame metadata cache and preview window
		self._ef_metadata_cache = {}
		self._ef_icon_indices = {}
		self.experimental_frame_preview = None
		self._pending_left_click = None

		isz = (16, 16)
		il = wx.ImageList(isz[0], isz[1])

		self.fileidx = il.Add(wx.ArtProvider.GetBitmap(wx.ART_NORMAL_FILE, wx.ART_OTHER, isz))

		self.fldridx = il.Add(load_and_resize_image("folder_close.png"))
		self.fldropenidx = il.Add(load_and_resize_image("folder_open.png"))
		self.atomicidx = il.Add(load_and_resize_image("atomic.png"))
		self.coupledidx = il.Add(load_and_resize_image("coupled.png"))
		self.pythonfileidx = il.Add(load_and_resize_image("py.png"))
		self.pythoncfileidx = il.Add(load_and_resize_image("pyc.png"))
		self.not_importedidx = il.Add(load_and_resize_image("no_ok.png"))
		self.SetImageList(il)
		self.il = il

		self.root = self.AddRoot(os.path.basename(DOMAIN_PATH))  # type: ignore  # noqa: F821
		self.SetItemBold(self.root)

		self.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self.OnRightItemClick)
		self.Bind(wx.EVT_RIGHT_DOWN, self.OnRightClick)
		self.Bind(wx.EVT_TREE_ITEM_MIDDLE_CLICK, self.OnMiddleClick)
		self.Bind(wx.EVT_LEFT_DOWN, self.OnLeftClick)
		self.Bind(wx.EVT_LEFT_UP, self.OnLeftUp)
		self.Bind(wx.EVT_MOTION, self.OnMotion)
		self.Bind(wx.EVT_TREE_BEGIN_DRAG, self.OnBeginDrag)

		self.InsertItemBefore = self.InsertItem
		self.SetPyData = self.SetItemData
		self.GetPyData = self.GetItemData
		self.GetItemPyData = self.GetItemData

	@classmethod
	def AddToSysPath(self, absdName):
		"""Add path to the sys.path module"""

		### add directory to the sys.path for importing
		if absdName not in sys.path:
			sys.path.append(absdName)

		dirname = os.path.dirname(absdName)

		### if external domain we add also the dirname directory
		if not dirname.startswith(DOMAIN_PATH):  # type: ignore  # noqa: F821
			if dirname not in sys.path:
				### insert at position 2 before the path of the devsimpy source directory!
				sys.path.insert(2, dirname)

		### if module from Domain we add the DOMAIN_PATH is sys.path
		elif DOMAIN_PATH not in sys.path:  # type: ignore  # noqa: F821
			### Add DOMAIN_PATH and its parent directory to the sys.path
			### in order to allows the user to import their module using Domain. or directly without the name of domain
			sys.path.extend([DOMAIN_PATH, os.path.dirname(DOMAIN_PATH)])  # type: ignore  # noqa: F821

	###
	def Populate(self, chargedDomainList=[]):  # noqa: B006
		"""Populate the Tree from a list of domain path."""

		assert self.root != None, _("Missing root")
		# import threading

		### add DOMAIN_PATH in sys.path whatever happens
		LibraryTree.AddToSysPath(DOMAIN_PATH)  # type: ignore  # noqa: F821

		# L = []
		for absdName in chargedDomainList:
			### add absdName to sys.path (always before InsertNewDomain)
			LibraryTree.AddToSysPath(absdName)
			
			subdomains = self.GetSubDomain(
			    absdName,
    			self.GetDomainList(absdName),
			)

			self.InsertNewDomain(
				absdName,
				self.root,
				next(iter(subdomains.values()))
			)  

		wx.CallAfter(self.SortChildren, self.root)

	###
	def OnBeginDrag(self, evt):
		"""Cancel the pending left-click when a drag starts."""
		self._pending_left_click = None
		evt.Skip()

	def _set_library_status(self, message):
		"""Display ``message`` on the application status bar when available."""
		mainW = getTopLevelWindow()

		if mainW is None:
			return

		statusbar = getattr(mainW, "statusbar", None)

		if statusbar is None:
			return

		try:
			printOnStatusBar(statusbar, {0: str(message or ""), 1: ""})
		except Exception:  # noqa: S110
			pass

	def GetExperimentalFrameMetadata(self, path):
		"""Return valid Experimental Frame metadata cached for an `.amd` archive."""
		path = str(path or "")

		if not path.lower().endswith(".amd") or not os.path.isfile(path):
			return None

		try:
			stat = os.stat(path)
		except OSError:
			return None

		cached = self._ef_metadata_cache.get(path)

		if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
			return cached[2]

		metadata = read_library_experimental_frame(path)
		self._ef_metadata_cache[path] = (stat.st_mtime_ns, stat.st_size, metadata)
		return metadata

	def _experimental_frame_icon(self, base_index):
		"""Return an image list index with an Experimental Frame badge."""
		try:
			base_index = int(base_index)
		except (TypeError, ValueError):
			return base_index

		if base_index in self._ef_icon_indices:
			return self._ef_icon_indices[base_index]

		try:
			base = self.il.GetBitmap(base_index)
			width, height = base.GetWidth(), base.GetHeight()
			bitmap = wx.Bitmap(width, height, 32)
			dc = wx.MemoryDC(bitmap)

			try:
				dc.SetBackground(wx.Brush(wx.Colour(0, 0, 0, 0)))
				dc.Clear()
				dc.DrawBitmap(base, 0, 0, True)
				diameter = max(6, min(width, height) // 2)
				center_x = width - diameter // 2 - 1
				center_y = height - diameter // 2 - 1
				dc.SetPen(wx.Pen(wx.WHITE, 1))
				dc.SetBrush(wx.Brush(wx.Colour(0, 120, 215)))
				dc.DrawCircle(center_x, center_y, diameter // 2)
				dc.SetPen(wx.Pen(wx.WHITE, 1))
				dc.DrawLine(center_x - 2, center_y, center_x - 1, center_y + 1)
				dc.DrawLine(center_x - 1, center_y + 1, center_x + 2, center_y - 2)
			finally:
				dc.SelectObject(wx.NullBitmap)

			index = self.il.Add(bitmap)
			self._ef_icon_indices[base_index] = index
			return index
		except Exception:
			return base_index

	def BuildItemToolTip(self, item, path):
		"""Return the tooltip displayed for a library tree item."""
		path = str(path or "")

		if os.path.isdir(path):
			model_list = self.GetModelList(path)
			domain_list = self.GetDomainList(path)
			tip = "".join([_(" Path: "), path, "\n"])

			if model_list:
				tip += "".join([_("\n Models:\n  -"), "\n  -".join(model_list)])
			else:
				tip += "\n"

			if len(domain_list) > 0:
				tip += _("\n\nSub-Domains:")

				if len(domain_list) == 1:
					tip += " " + domain_list[0]
				else:
					tip += "\n  -".join(domain_list)
		else:
			module = BlockFactory.GetModule(path)
			info = Container.CheckClass(path)

			if isinstance(module, (tuple, Exception)):
				doc = str(module)
			elif isinstance(info, tuple):
				doc = str(info)
			else:
				doc = inspect.getdoc(module)

			tip = doc if doc is not None else _("No documentation for selected model.")
			representation = self.BuildModelRepresentation(item, path)

			if representation:
				tip = f"{tip}\n\n{representation}" if tip else representation

		### add maccabe metric info
		if item in self.MetricDico:
			mcc = self.MetricDico[item]["mcc"]
			size = self.MetricDico[item]["size"]
			tip = "".join(
				[
					tip,
					"\n\n",
					_("MacCabe metric: %d") % mcc,
					"\n\n",
					_("Size (bytes): %d") % size,
				]
			)

		return tip

	def BuildModelRepresentation(self, item, path):
		"""Return the model type and Experimental Frame information for a tooltip."""
		path = str(path or "")

		if not path or os.path.isdir(path):
			return ""

		label = (
			self.GetItemText(item)
			if item is not None and getattr(item, "IsOk", lambda: False)()
			else os.path.splitext(os.path.basename(path))[0]
		)
		lower = path.lower()

		if lower.endswith(".amd"):
			metadata = self.GetExperimentalFrameMetadata(path)

			if metadata:
				model_label = str(label or metadata.get("model_label") or "").strip()
				model_class = str(metadata.get("model_class") or "").strip()
				title = model_label

				if model_class and model_class != model_label:
					title += f" ({model_class})"

				return "\n".join(
					[
						_("Atomic model: %s") % title,
						experimental_frame_hover_text(metadata),
						_("Left-click to view the Experimental Frame."),
					]
				)

			return "\n".join(
				[
					_("Atomic model: %s") % label,
					_("Experimental Frame: not stored in the .amd archive."),
				]
			)

		if lower.endswith(".cmd"):
			return "\n".join(
				[
					_("Coupled model: %s") % label,
					_("Experimental Frame: not applicable to coupled models."),
				]
			)

		if lower.endswith((".py", ".pyc")):
			return "\n".join(
				[
					_("Python model: %s") % label,
					_("Experimental Frame: no .amd archive."),
				]
			)

		return ""

	def OnMotion(self, evt):
		"""Motion engine over item."""
		pos = evt.GetPosition()

		if evt.LeftIsDown() and self._pending_left_click is not None:
			start = self._pending_left_click[1]

			if abs(pos.x - start.x) > 4 or abs(pos.y - start.y) > 4:
				self._pending_left_click = None

		item, flags = self.HitTest(pos)
		item_flags = getattr(wx, "TREE_HITTEST_ONITEMLABEL", 0) | getattr(
			wx, "TREE_HITTEST_ONITEMICON", 0
		)

		if item.IsOk() and (flags & item_flags) and not evt.LeftIsDown():
			path = self.GetItemData(item)
			self.SetToolTip(self.BuildItemToolTip(item, path))
		else:
			self.SetToolTip(None)

		### else the drag and drop dont run
		evt.Skip()

	###
	def OnLeftClick(self, evt):
		"""Left click has been invoked."""
		pos = evt.GetPosition()
		item, flags = self.HitTest(pos)
		item_flags = getattr(wx, "TREE_HITTEST_ONITEMLABEL", 0) | getattr(
			wx, "TREE_HITTEST_ONITEMICON", 0
		)

		if item.IsOk() and (flags & item_flags):
			self._pending_left_click = (item, wx.Point(pos.x, pos.y))
		else:
			self._pending_left_click = None

		self.UnselectAll()
		mainW = getTopLevelWindow()

		try:
			printOnStatusBar(mainW.statusbar, {0: "", 1: ""})
		except Exception:  # noqa: S110
			pass

		# self.SetFocus()
		evt.Skip()

	def OnLeftUp(self, evt):
		"""Complete a left click and show a stored Experimental Frame."""
		pending = self._pending_left_click
		self._pending_left_click = None

		if pending is not None:
			item, start = pending
			pos = evt.GetPosition()

			if abs(pos.x - start.x) <= 4 and abs(pos.y - start.y) <= 4:
				current_item, flags = self.HitTest(pos)
				item_flags = getattr(wx, "TREE_HITTEST_ONITEMLABEL", 0) | getattr(
					wx, "TREE_HITTEST_ONITEMICON", 0
				)

				if (
					current_item.IsOk()
					and current_item == item
					and (flags & item_flags)
				):
					path = self.GetItemData(item)

					if not os.path.isdir(path):
						self.HandleExperimentalFrameClick(item, path)

		evt.Skip()

	def HandleExperimentalFrameClick(self, item, path):
		"""Show the Experimental Frame stored in a left-clicked `.amd` model."""
		path = str(path or "")

		if not path or os.path.isdir(path) or not path.lower().endswith(".amd"):
			return None

		metadata = self.GetExperimentalFrameMetadata(path)

		if metadata is None:
			self.CloseExperimentalFramePreview()
			self._set_library_status(
				_("No Experimental Frame stored in %s.") % os.path.basename(path)
			)
			return None

		frame = self.ShowExperimentalFrame(path)

		if frame is not None:
			self._set_library_status(
				_("Experimental Frame preview for '%s'.")
				% os.path.splitext(os.path.basename(path))[0]
			)

		return frame

	def ShowExperimentalFrame(self, path):
		"""Display the Experimental Frame stored in the `.amd` archive at ``path``."""
		path = str(path or "")
		metadata = self.GetExperimentalFrameMetadata(path)

		if metadata is None:
			return None

		structure = build_library_experimental_frame(path, metadata)

		if structure is None:
			self._set_library_status(
				_("Unable to build the Experimental Frame for %s.")
				% os.path.basename(path)
			)
			return None

		label = (
			os.path.splitext(os.path.basename(path))[0].strip()
			or str(metadata.get("model_label") or "").strip()
		)
		frame = self.experimental_frame_preview

		try:
			if frame is not None and frame.IsBeingDeleted():
				frame = None
		except Exception:
			frame = None

		if frame is None:
			frame = ExperimentalFramePreviewFrame(
				self,
				label,
				structure,
				metadata,
				path,
			)
			self.experimental_frame_preview = frame
		else:
			frame.UpdateExperimentalFrame(label, structure, metadata, path)

		frame.Show()
		frame.Raise()
		return frame

	def CloseExperimentalFramePreview(self):
		"""Close the Experimental Frame preview window if it is open."""
		frame = self.experimental_frame_preview
		self.experimental_frame_preview = None

		if frame is None:
			return

		try:
			if not frame.IsBeingDeleted():
				frame.Destroy()
		except Exception:  # noqa: S110
			pass

	###
	def OnMiddleClick(self, evt):
		"""Middle click has been invoked."""
		item_selected = evt.GetItem()

		if not self.ItemHasChildren(item_selected):
			path = self.GetItemPyData(item_selected)
			mainW = getTopLevelWindow()
			nb2 = mainW.GetDiagramNotebook()
			canvas = nb2.GetPage(nb2.GetSelection())
			### define path for Python and model component

			if path.endswith(".py"):
				### create component
				m = BlockFactory.CreateBlock(
					canvas=canvas,
					x=140,
					y=140,
					label=self.GetItemText(item_selected),
					id=0,
					inputs=1,
					outputs=1,
					python_file=path,
					model_file="",
				)
				if m:
					# Adding graphical model to diagram
					canvas.AddShape(m)

					sys.stdout.write(_("Adding DEVSimPy model: \n"))
					sys.stdout.write(repr(m))

					# focus
					# canvas.SetFocus()

			else:
				sys.stdout.write(_("This option has not been implemented yet. \n"))

	###
	def OnRightClick(self, evt):
		"""Right click has been invoked."""
		pos = evt.GetPosition()
		item, _ = self.HitTest(pos)

		# if no, evt.Skip is propagated to OnRightItemClick
		if not item.IsOk():
			self.PopupMenu(Menu.LibraryPopupMenu(self).get(), pos)
		else:
			self.SelectItem(item)
			evt.Skip()

	###
	def OnRightItemClick(self, evt):
		"""Right click on a item has been invoked."""
		self.PopupMenu(Menu.ItemLibraryPopupMenu(self).get(), evt.GetPoint())
		evt.Skip()

	###
	def OnDelete(self, evt):
		"""Delete the item from Tree"""

		item = self.GetFocusedItem()
		if item.IsOk():
			path = self.GetItemPyData(item)

			### msgbox to select what you wan to delete: file or/and item ?
			db = DeleteBox(self, wx.NewIdRef(), _("Delete Options"))

			if db.ShowModal() == wx.ID_OK:
				### delete file
				if db.rb2.GetValue():
					label = os.path.basename(path)

					if os.path.isdir(path):
						dial = wx.MessageDialog(
							None,
							_("Are you sure to delete from disk the librairie %s ?") % (label),
							_("Delete Directory"),
							wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
						)
						if dial.ShowModal() == wx.ID_YES:
							try:
								### delete directory
								shutil.rmtree(path)

								### delete item
								self.RemoveItem(item)

							except Exception as info:  
								sys.stdout.write(_("%s not deleted!\n Error: %s") % (label, info))

						dial.Destroy()

					else:
						dial = wx.MessageDialog(
							None,
							_("Are you sure to delete from disk the python file %s ?") % (label),
							_("Delete File"),
							wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
						)
						if dial.ShowModal() == wx.ID_YES:
							try:
								### delete file
								os.remove(path)

								### delete item
								self.RemoveItem(item)

							except Exception as info:  
								info = str(info)
								sys.stdout.write(_("%s not deleted! \n Error: %s") % (label, info))

						dial.Destroy()

				else:
					self.RemoveItem(item)

				###TODO unload associated module

		else:
			wx.MessageBox(_("No library selected!"), _("Delete Manager"))

	def UpdateSubLib(self, path: str) -> bool:
		"""Do update lib."""
		### reload .py module from path
		for s in module_list(path):
			module_name = ".".join(s.split(".")[1:])
			if module_name in sys.modules:
				module = sys.modules[module_name]
				dirname = os.path.dirname(module.__file__)
				try:
					### .amd or .cmd
					if zipfile.is_zipfile(dirname):
						zf = Zip(dirname)
						if isinstance(zf.ReImport(), Exception):
							return False
					else:
						importlib.reload(module)
				except Exception:  
					return False
		return True

	###
	@BuzyCursorNotification
	def OnUpdateSubLib(self, evt):
		"""ReImport all module (.py and .amd/.cmd) in lib."""
		item = self.GetFocusedItem()
		path = self.GetItemPyData(item)
		if self.UpdateSubLib(path):
			NotificationMessage(
				_("Information"),
				_("%s has been updated!") % os.path.basename(path),
				parent=self,
				timeout=5,
			)
		else:
			NotificationMessage(
				_("Error"),
				_("%s has not been updated! See traceback for more information")
				% os.path.basename(path),
				parent=self,
				timeout=5,
			)

	###
	def OnNewModel(self, evt):
		"""New model action has been invoked."""

		mainW = getTopLevelWindow()
		nb2 = mainW.GetDiagramNotebook()
		canvas = nb2.GetPage(nb2.GetSelection())

		gmwiz = Container.ShapeCanvas.OnStartWizard(canvas, evt)

		### update the view of the domain
		if gmwiz:
			### save .dat file in the .cmd or .amd
			m = BlockFactory.CreateBlock(
				label=gmwiz.label,
				inputs=gmwiz.inputs,
				outputs=gmwiz.outputs,
				python_file=gmwiz.python_path,
				model_file=gmwiz.model_path,
			)
			if m:
				### build the AI-generated coupled structure before saving
				gmwiz.apply_coupled_structure(m)

				if not m.SaveFile(gmwiz.model_path):
					dlg = wx.MessageDialog(
						self,
						_("Error saving file %s\n") % os.path.basename(gmwiz.model_path),
						gmwiz.label,
						wx.OK | wx.ICON_ERROR,
					)
					dlg.ShowModal()

				else:
					item = self.ItemDico[os.path.dirname(gmwiz.model_path)]
					self.UpdateDomain(self.GetPyData(item))

					### sort all item
					self.SortChildren(self.root)

		# Cleanup
		if gmwiz:
			gmwiz.Destroy()

	def OnNewDir(self, evt):
		"""New dir has been invoked."""
		parent_item = self.GetFocusedItem()
		parent_item_path = self.GetPyData(parent_item)

		dialog = wx.DirDialog(
			self,
			_("Choose a new directory:"),
			parent_item_path,
			style=wx.DD_DEFAULT_STYLE | wx.DD_NEW_DIR_BUTTON,
		)
		new_path = dialog.GetPath() if dialog.ShowModal() == wx.ID_OK else None
		dialog.Destroy()

		if new_path:
			# Getting the list of directories
			new_dir = os.listdir(new_path)
			if len(new_dir) == 0 and not "__init__.py" in new_dir:
				ImportLibrary.CreateInitFile(new_path)

			### add the new sub librarie
			self.InsertNewDomain(new_path, parent_item)

			### update of the parent domain imply the remove of the sub directory in the tree
			### after the new sud dir creation, you must create new model inside in order take the sub directory alive in the lib tree
			### if no new model is created in the new dir, it desaper during the updated of the domain!
			# self.UpdateDomain(parent_item_path)

			### sort all item
			# self.SortChildren(self.root)

	###
	def GetDomainList(self, dName):
		"""Get the list of sub-directory of dName directory"""

		if dName.startswith("http"):
			o = urlparse(dName)  # type: ignore # noqa: F821
			if dName.startswith("https"):
				c = http.client.HTTPSConnection(o.netloc)
			else:
				c = http.client.HTTPConnection(o.netloc)
			c.request("GET", o.path + "/__init__.py")

			r = c.getresponse()

			code = r.read()
			if r.status == 200:
				exec(code)  # noqa: S102
				return __all__  # type: ignore # noqa: F821
			else:
				return []

		else:
			return (
				[
					f
					for f in os.listdir(dName)
					if os.path.isdir(os.path.join(dName, f))
					and f not in LibraryTree.EXCLUDE_DOMAIN
					and f != "__pycache__"
				]
				if os.path.isdir(dName)
				else []
			)

	###
	def GetItemChildren(self, item, recursively=False):
		"""Return the children of item as a list. This method is not )
		part of the API of any tree control, but very convenient to
		have available.
		"""

		children = []
		child, cookie = self.GetFirstChild(item)
		while child:
			children.append(child)
			if recursively:
				children.extend(self.GetItemChildren(child, True))
			child, cookie = self.GetNextChild(item, cookie)
		return children

	@staticmethod
	def GetPYFileList(dName, ext=".py"):
		"""Return .py files that are instanciable."""

		### import are here because the simulator (PyDEVS or PyPDEVS) require it
		from DomainInterface import DomainBehavior
		from DomainInterface import DomainStructure

		try:
			name_list = getPYFileListFromInit(os.path.join(dName, "__init__.py"), ext)
		except Exception as info:  
			py_file_list = []
			# if dName contains a python file, __init__.py is forced
			if os.path.isdir(dName):
				for f in os.listdir(dName):
					if f.endswith(ext):
						sys.stderr.write(_(f"Exception, {dName} not imported: {info} \n"))  # noqa: INT001
						break
		else:
			py_file_list = []
			for s in name_list:
				python_file = os.path.join(dName, s + ext)

				### test if tmp is only composed by python file (case of the user write into the __init__.py file directory name is possible ! then we delete the directory names)
				if os.path.isfile(python_file):
					cls = GetClass(python_file)

					if cls is not None and not isinstance(cls, tuple):
						### only model that herite from DomainBehavior or DomainStructure is shown in lib
						if issubclass(cls, DomainBehavior) or issubclass(cls, DomainStructure):
							py_file_list.append(s)
						else:
							sys.stderr.write(
								_(
									f"{s} not imported: Class is not DomainBehavior (atomic) or DomainStructure (coupled)\n" # noqa: INT001
								)
							)  

					### If cls is tuple, there is an error but we load the model to correct it.
					### If its not DEVS model, the Dnd don't allows the instantiation and when the error is corrected, it don't appear before a update.
					else:
						py_file_list.append(s)

		return py_file_list

	###
	def GetModelList(self, dName):
		"""Get the list of files from dName directory."""

		### list of py file from __init__.py
		if LibraryTree.EXT_LIB_PYTHON_FLAG:
			### list of py file from url
			if dName.startswith("http"):
				o = urlparse(dName)  # type: ignore # noqa: F821
				c = http.client.HTTPConnection(o.netloc)
				c.request("GET", o.path + "/__init__.py")

				r = c.getresponse()
				code = r.read()

				if r.status == 200:
					exec(code)  # noqa: S102
					tmp = [
						s
						for s in __all__ # type: ignore  # noqa: F821
						if s.replace("\n", "")
						.replace("\t", "")
						.replace(",", "")
						.replace('"', "")
						.replace("'", "")
						.strip()
					]  
					### test if the content of __init__.py file is python file (isfile equivalent)
					py_file_list = [
						s for s in tmp if "python" in urlopen(dName + "/" + s + ".py").info().type  # type: ignore  # noqa: F821
					] 

				else:
					py_file_list = []

				return py_file_list
			else:
				py_file_list = LibraryTree.GetPYFileList(dName)

				### try to list the pyc file
				if py_file_list == []:
					py_file_list = LibraryTree.GetPYFileList(dName, ".pyc")

		else:
			py_file_list = []

		# list of amd and cmd files

		devsimpy_file_list = (
			[
				f
				for f in os.listdir(dName)
				if os.path.isfile(os.path.join(dName, f))
				and (f[:2] != "__")
				and (f.endswith(LibraryTree.EXT_LIB_FILE))
			]
			if os.path.exists(dName)
			else []
		)

		return py_file_list + devsimpy_file_list

	def AddComponent(self, item, parentPath, parent, p=None):
		"""Return id and error of item when added."""

		come_from_net = parentPath.startswith("http")

		if item.lower().endswith((".amd", ".cmd")):
			### gestion de l'importation de module (.py) associé au .cmd si le fichier .py n'a jamais été decompresssé (pour edition par exemple)
			if not come_from_net:
				path = os.path.join(parentPath, item)
				zf = Zip(path)
				module = zf.GetModule()
				image_file = zf.GetImage()
			else:
				path = f"{parentPath}/{item}.py"
				module = load_module_from_net(path)  # type: ignore # noqa: F821

			### check error
			error = isinstance(module, Exception) or not Zip.GetBehavioralPythonFile(path)

			mcc = 0.0

			### change icon depending on the error and the presence of image in amd
			if error:
				img = self.not_importedidx
			elif image_file is not None:
				img = self.il.Add(image_file.ConvertToBitmap())
			else:
				if item.lower().endswith(".cmd"):
					img = self.coupledidx
				else:
					img = self.atomicidx
					### mcc compuation only for atomic model
					mcc = GetMacCabeMetric(path)

			### highlight atomic models that store a valid Experimental Frame
			if (
				not come_from_net
				and item.lower().endswith(".amd")
				and self.GetExperimentalFrameMetadata(path)
			):
				img = self._experimental_frame_icon(img)

			### insert into the tree
			id = self.InsertItemBefore(p if p else parent, 0, os.path.splitext(item)[0], img, img)

			### size of model
			size = 0 if error else sys.getsizeof(module)

		else:
			path = (
				os.path.join(parentPath, f"{item}.py")
				if not come_from_net
				else f"{parentPath}/{item}.py"
			)

			### try for .pyc
			ispyc = False
			if not os.path.exists(path):
				path = (
					os.path.join(parentPath, f"{item}.pyc")
					if not come_from_net
					else f"{parentPath}/{item}.pyc"
				)
				ispyc = True

			### Chedk error for DEVS instance
			devs = Container.CheckClass(path)
			error = isinstance(devs, tuple)

			### define the propriate img depending on error
			img = (
				self.not_importedidx
				if error
				else self.pythoncfileidx
				if ispyc
				else self.pythonfileidx
			)

			### insert in the tree
			id = self.InsertItemBefore(p if p else parent, 0, item, img, img)

			# mcc = float(subprocess.check_output('python {} {}'.format('Complexity.py', path), shell = True))
			mcc = GetMacCabeMetric(path)

			### size of model
			size = sys.getsizeof(devs) if not error else 0

		self.SetPyData(id, path)

		self.MetricDico.update({id: {"mcc": mcc, "parent": parent, "size": size}})

		mcc_sum = sum([d["mcc"] for id, d in self.MetricDico.items() if d["parent"] == parent])
		size_sum = sum([d["size"] for id, d in self.MetricDico.items() if d["parent"] == parent])
		self.MetricDico.update({parent: {"mcc": mcc_sum, "parent": None, "size": size_sum}})

		return (id, error)

	###
	def InsertNewDomain(self, dName, parent, L=[]):  # noqa: B006
		"""Recurrent function that insert new Domain on library panel."""

		### first only for the root
		if dName not in list(self.ItemDico.keys()):
			label = (
				os.path.basename(dName)
				if not dName.startswith("http")
				else [a for a in dName.split("/") if a != ""][-1]
			)
			id = self.InsertItemBefore(parent, 0, label)
			self.SetItemImage(id, self.fldridx, wx.TreeItemIcon_Normal)
			self.SetItemImage(id, self.fldropenidx, wx.TreeItemIcon_Expanded)
			self.SetItemBold(id)
			self.ItemDico.update({dName: id})
			self.SetPyData(id, dName)

		### end
		if L == []:
			return

		item = L.pop(0)

		isstr = isinstance(item, str)
		isdict = isinstance(item, dict)

		### element to insert in the list
		D = []

		### if child is build from DEVSimPy
		if isstr:
			### parent is retrieved from dict
			parent = self.ItemDico[dName]
			assert parent != None

			### parent path
			parentPath = self.GetPyData(parent)

			### comma replace
			item = item.strip()

			### only for atomic or coupled model (atomic model is readed from __init__, so no extention)
			id, error = self.AddComponent(item, parentPath, parent)

			### error info back propagation
			if error:
				while parent:
					self.SetItemImage(parent, self.not_importedidx, wx.TreeItemIcon_Normal)
					### next parent item
					parent = self.GetItemParent(parent)

			### insertion des donnees dans l'item et gestion du ItemDico
			self.ItemDico.update({os.path.join(parentPath, item): id})

		### si le fils est un sous repertoire contenant au moins un fichier (all dans __init__.py different de [])
		elif isdict and list(item.values()) != [[]]:
			parentPath = next(iter(item.keys()))

			### name to insert in the tree
			dName = os.path.basename(parentPath)

			### new parent
			parent = (
				self.ItemDico[os.path.dirname(parentPath)]
				if not dName.startswith("http")
				else self.ItemDico[parentPath.replace("/" + dName, "")]
			)

			assert parent != None

			### insert of the fName above the parent
			id = self.InsertItemBefore(parent, 0, dName)

			self.SetItemBold(id)
			self.SetItemImage(id, self.fldridx, wx.TreeItemIcon_Normal)
			self.SetItemImage(id, self.fldropenidx, wx.TreeItemIcon_Expanded)

			### stockage du parent avec pour cle le chemin complet avec extention (pour l'import du moule dans le Dnd)
			self.ItemDico.update({parentPath: id})
			self.SetPyData(id, parentPath)

			self.MetricDico.update({id: {"mcc": 0.0, "parent": parent, "size": 0}})
			self.MetricDico.update({parent: {"mcc": 0.0, "parent": None, "size": 0}})

			### for the childrens of the sub-domain
			for elem in next(iter(item.values())):
				# if simple element (coupled or atomic model)
				if isinstance(elem, str):
					### replace the spaces
					elem = elem.strip()  # replace(' ','')

					### transiant parent
					p = self.ItemDico[parentPath]
					assert p != None

					id, error = self.AddComponent(elem, parentPath, parent, p)

					### error info back propagation
					if error:
						### insert error to the doc field
						while p:
							self.SetItemImage(p, self.not_importedidx, wx.TreeItemIcon_Normal)
							### next parent item
							p = self.GetItemParent(p)

					self.ItemDico.update({os.path.join(parentPath, elem): id})

				else:
					### in order to go up the information in the list
					D.append(elem)

			### update with whole name
			dName = parentPath

		### for spash screen
		try:
			### format the string depending the nature of the item
			info = (
				" ".join(
					[
						os.path.basename(parentPath),
						"from",
						os.path.basename(os.path.dirname(parentPath)),
					]
				)
				if isdict
				else " ".join([item, "from", os.path.basename(dName)])
			)
			pub.sendMessage("object.added", message=f"Loading {info} domain...")
		except Exception:  # noqa: S110
			pass

		### managment of the recursion
		if D:
			self.InsertNewDomain(dName, parent, D)

		try:
			self.SortChildren(parent)
		except Exception:  # noqa: S110
			pass

		return self.InsertNewDomain(dName, parent, L)

	###
	def GetSubDomain(self, dName, domainSubList=[]):  # noqa: B006
		"""Get the dico composed by all of the sub domain of dName.
		(like{'../Domain/PowerSystem': ['PSDomainStructure', 'PSDomainBehavior', 'Object', 'PSSDB', {'../Domain/PowerSystem/Rt': []}, {'../Domain/PowerSystem/PowerMachine': ['toto.cmd', 'Integrator.cmd', 'titi.cmd', 'Mymodel.cmd', {'../Domain/PowerSystem/PowerMachine/TOTO': []}]}, {'../Domain/PowerSystem/Sources': ['StepGen', 'SinGen', 'CosGen', 'RampGen', 'PWMGen', 'PulseGen', 'TriphaseGen', 'ConstGen']}, {'../Domain/PowerSystem/Sinks': ['To_Disk', 'QuickScope']}, {'../Domain/PowerSystem/MyLib': ['', 'model.cmd']}, {'../Domain/PowerSystem/Hybrid': []}, {'../Domain/PowerSystem/Continuous': ['WSum', 'Integrator', 'Gain', 'Gain2', 'NLFunction']}]}
		)
		"""

		### on comptabilise les fichiers si il y en a dans le rep courant (la recusion s'occupe des sous domaines)
		D = {dName: self.GetModelList(dName)}

		if domainSubList == []:
			### attention il faut que le fichier __init__.py respecte une certain ecriture
			return D

		### on lance la recursion sur les repertoires fils
		D[dName].extend(
			[
				self.GetSubDomain(
					os.path.join(dName, d), self.GetDomainList(os.path.join(dName, d))
				)
				for d in domainSubList
			]
		)

		return D

	###
	def GetChildRoot(self):
		"""Return the list compsed by the childs of the Root"""
		return [str(self.GetItemText(s)) for s in self.GetItemChildren(self.root)]

	###
	def IsChildRoot(self, dName):
		"""Return True if dName library has child Root"""
		return dName in self.GetChildRoot()

	###
	def HasString(self, s=""):
		"""Return s parameter if exists in opened libraries"""
		return s in [str(self.GetItemText(item)) for item in list(self.ItemDico.values())]

	###
	def CheckItem(self, path):
		"""Check if the model is valide"""

		item = self.ItemDico[path]
		file_path = f"{path}.py"

		### try to find pyc files
		if not os.path.exists(file_path):
			file_path = f"{path}.pyc"

		if os.path.exists(file_path):
			### Check the class
			info = Container.CheckClass(file_path)

			### there is error during the chek of class?
			if isinstance(info, tuple):
				### if module are missing, we propose to install him with pip
				if ModuleNotFoundError in info:
					package = info[1].name
					if install_and_import(package):
						wx.CallAfter(self.UpdateAll)

				### else there is an error in the code of the model...
				else:
					### recompile if no error
					info = recompile(path_to_module(file_path))

					### there is error during recompilation?
					if isinstance(info, (Exception, str)):
						### Until it has parent, we redifine icon to inform user
						while item:
							### change image
							self.SetItemImage(item, self.not_importedidx, wx.TreeItemIcon_Normal)
							### next parent item
							item = self.GetItemParent(item)
					else:
						### change image
						self.SetItemImage(item, self.pythonfileidx, wx.TreeItemIcon_Normal)

						#### Until it has parent, we redifine icon to inform user
						while item:
							#### change image
							self.SetItemImage(
								item,
								self.fldropenidx if self.IsExpanded(item) else self.fldridx,
								wx.TreeItemIcon_Normal,
							)
							#### next parent item
							item = self.GetItemParent(item)
		else:
			sys.stdout.write("File %s is not checked!")

	###
	def UpdateDomain(self, path):
		"""Update the Tree Library with new path of the corresponding domain."""

		bn = os.path.basename(path)
		dl = self.GetDomainList(path)

		### only of the path is in the tree
		if self.HasString(bn):
			### try to find focused item from dName
			try:
				item = self.ItemDico[path]
			### if dName is not present in ItemDico but exist and represent the same directory, we find the path strored in ItemDico
			except KeyError:
				for p in [a for a in self.ItemDico if a.endswith(bn)]:
					item = self.ItemDico[p]

			### save parent before deleting item
			parent = self.GetItemParent(item)

			### save expanded info before deleting item
			L = [path] if self.IsExpanded(item) else []
			for k, v in list(self.ItemDico.items()):
				if self.IsExpanded(v):
					L.append(k)

			### remove for create udpated new item
			self.RemoveItem(item)

			LL = next(iter(self.GetSubDomain(path, dl).values()))

			### insertion du nouveau domain
			self.InsertNewDomain(path, parent, LL)

			### module checking
			for d in [a for a in LL if isinstance(a, dict)]:
				name_list = next(iter(d.values()))
				if name_list:
					for name in [
						a
						for a in name_list
						if not isinstance(a, dict) and not a.endswith((".cmd", ".amd"))
					]:
						self.CheckItem(os.path.join(next(iter(d.keys())), name))

			### restor expanded item
			for item in [self.ItemDico[name] for name in L]:
				self.Expand(item)

	@BuzyCursorNotification
	def OnUpdateAll(self, event):
		"""Update all imported domain."""
		result = self.UpdateAll()
		if len(result) == 0:
			NotificationMessage(
				_("Information"), _("All libraries have been succeffully updated!"), self, timeout=5
			)
		else:
			NotificationMessage(
				_("Error"),
				_("The following libraries updates crash:\n %s")
				% " \n".join(map(os.path.basename, result)),
				self,
				timeout=5,
			)

	def OnMCCClick(self, event):
		"""MCC button has been clicked."""
		tb = event.GetEventObject()
		LibraryTree.COMPARE_BY_MACABE_METRIC = not tb.GetToolState(Menu.ID_MCC_LIB)
		self.OnUpdateAll(event)

	###
	def UpdateAll(self):
		"""Update all loaded libraries."""

		fault = set()
		### update all Domain
		for item in self.GetItemChildren(self.GetRootItem()):
			path = self.GetItemPyData(item)
			if self.UpdateSubLib(path):
				self.UpdateDomain(self.GetPyData(item))
			else:
				fault.add(path)

		### to sort domain
		wx.CallAfter(self.SortChildren, self.root)

		return fault

	def OnCompareItems(self, item1, item2):
		"""Overriden method OnCompareItems used by sortChildren."""

		if LibraryTree.COMPARE_BY_MACABE_METRIC:
			t1 = float(self.MetricDico[item1]["mcc"])
			t2 = float(self.MetricDico[item2]["mcc"])

			if t1 > t2:
				return -1
			if t1 == t2:
				return 0
			return 1
		else:
			t1 = self.GetItemText(item1)
			t2 = self.GetItemText(item2)

			if t1 < t2:
				return -1
			if t1 == t2:
				return 0
			return 1

	###
	def RemoveItem(self, item):
		"""Remove item from Tree and also the corresponding elements of ItemDico."""
		bn = os.path.basename(self.GetPyData(item))

		### delete all references from the ItemDico
		for key in self.ItemDico.copy():
			if bn in key.split(os.sep):
				del self.ItemDico[key]

		self.Delete(item)

		mainW = getTopLevelWindow()
		mainW.SaveLibraryProfile()

	###
	def OnItemRefresh(self, evt):
		"""Refresh action has been invoked."""

		try:
			item = self.GetSelection()
			path = self.GetItemPyData(item)
			ext = os.path.splitext(path)[1]

			if ext in (".py", ".pyc"):
				self.CheckItem(os.path.splitext(path)[0])
			else:
				self.CheckItem(path)
		except Exception:  
			NotificationMessage(
				_("Error"),
				_("Error updating the model %s") % self.GetItemText(item),
				self,
				timeout=5,
			)
		finally:
			if self.GetItemImage(item) != 1:
				NotificationMessage(
					_("Information"),
					_("Model %s has been succeffully updated!") % self.GetItemText(item),
					self,
					timeout=5,
				)

	###
	def OnItemEdit(self, evt):
		"""Edition menu has been invoked."""

		item = self.GetSelection()
		path = self.GetItemPyData(item)

		### virtual DEVS component just for edition
		devscomp = DEVSComponent()

		### path depends on the nature of droped component
		### if pure python path
		if path.endswith(".py"):
			devscomp.setDEVSPythonPath(path)
		### if devsimpy model
		elif zipfile.is_zipfile(path):
			# zf = Zip(path)
			devscomp.setDEVSPythonPath(os.path.join(path, getPythonModelFileName(path)))
			devscomp.model_path = path
		else:
			sys.stdout.write(_("The code of this type of model is not editable."))
			return

		### call frame editor
		DEVSComponent.OnEditor(devscomp, evt)

	###
	def OnDirRename(self, evt):
		"""Rename the directory of selected librarie."""

		item = self.GetSelection()
		name = self.GetItemText(item)

		### dialog to ask new label
		d = wx.TextEntryDialog(self, _("New file name:"), value=name, style=wx.OK)

		d.ShowModal()

		### new label
		new_label = d.GetValue()

		### only if new and old label are different
		if new_label != name:
			if new_label not in [
				os.path.basename(a) for a in self.ItemDico if not os.path.isfile(a)
			]:
				### path of file
				old_dirname = self.GetItemPyData(item)
				new_dirname = os.path.join(os.path.dirname(old_dirname), new_label)

				try:
					os.rename(old_dirname, new_dirname)
				except Exception:  
					sys.stdout.write(_("Rename failed!"))
				else:
					### change the path of the item and its childrens...
					for elem, itemTree in self.ItemDico.copy().items():
						if old_dirname in self.GetItemData(itemTree):
							self.SetItemData(itemTree, elem.replace(old_dirname, new_dirname))
							self.ItemDico[elem.replace(old_dirname, new_dirname)] = (
								self.ItemDico.pop(elem)
							)

					### change the name of dir in tree
					self.SetItemText(item, new_label)

					### update only the lib
					self.UpdateDomain(self.GetPyData(item))

					### sort all item
					self.SortChildren(self.root)
			else:
				wx.MessageBox(_("%s already exist!") % new_label, _("Error"), wx.OK | wx.ICON_ERROR)

	###
	def OnItemExport(self, evt):
		"""Export action has been invoked."""

		item = self.GetSelection()
		filename = self.GetPyData(item)

		old_dir_name, old_name, old_label, ext = getFilePathInfo(filename)

		# old_name = os.path.basename(filename)
		# old_dir_name = os.path.dirname(filename)
		# old_label, ext= old_name.split('.')

		new_name = None

		wcd = _("%s Files (*.%s)|*.%s|All files (*)|*") % (ext.upper(), ext, ext)
		save_dlg = wx.FileDialog(
			self,
			message=_("Export file as..."),
			defaultDir=old_dir_name,
			defaultFile=old_label,
			wildcard=wcd,
			style=wx.SAVE | wx.OVERWRITE_PROMPT,
		)

		if save_dlg.ShowModal() == wx.ID_OK:
			new_path = os.path.normpath(save_dlg.GetPath())
			new_name = os.path.basename(new_path)

		save_dlg.Destroy()

		if new_name:
			if new_name.endswith(ext):
				### if the new_name and old_name are different or the location is differente.
				### we need to rename the file and all of its content !
				if old_name != new_name or new_path != old_dir_name:
					if shutil.copyfile(filename, new_path) and Rename(
						new_path, new_name.split(".")[0]
					):
						### update only the lib
						self.UpdateDomain(old_dir_name)

						### sort all item
						self.SortChildren(self.root)

					else:
						sys.stdout.write(_("Export failed!"))
			else:
				wx.MessageBox(
					_("Extention of the new name must be the same!"),
					_("Error"),
					wx.OK | wx.ICON_ERROR,
				)

	###
	def OnItemRename(self, evt):
		"""Rename action has been invoked."""

		item = self.GetSelection()
		name = self.GetItemText(item)

		### dialog to ask new label
		d = wx.TextEntryDialog(self, _("New file name:"), value=name, style=wx.OK)

		d.ShowModal()

		### new label
		new_label = d.GetValue()

		### only if new and old label are different
		if new_label != name:
			if new_label not in [
				os.path.basename(a).split(".")[0] for a in self.ItemDico if os.path.isfile(a)
			]:
				### path of file
				filename = self.GetItemPyData(item)

				### Rename the filename with new_label
				if Rename(filename, new_label):
					### update only the lib
					self.UpdateDomain(os.path.dirname(self.GetPyData(item)))

					### sort all item
					self.SortChildren(self.root)
				else:
					sys.stdout.write(_("Rename failed!"))
			else:
				wx.MessageBox(_("%s already exist!") % new_label, _("Error"), wx.OK | wx.ICON_ERROR)

	###
	def OnItemDocumentation(self, evt):
		"""Display the item's documentation on miniFrame."""

		item = self.GetSelection()
		path = self.GetItemPyData(item)
		name = self.GetItemText(item)

		module = BlockFactory.GetModule(path)
		info = Container.CheckClass(path)

		if isinstance(info, tuple):
			doc = str(info)
		elif isinstance(module, tuple):
			doc = str(module)
		else:
			doc = inspect.getdoc(module)

		if doc:
			### Add maccabe complexity measure
			doc += "".join([_("\n\n MacCabe Complexity: %f") % self.MetricDico[item]["mcc"]])

			### Add maccabe complexity measure
			doc += "".join([_("\n\n Size (bytes): %d") % self.MetricDico[item]["size"]])

			dlg = wx.lib.dialogs.ScrolledMessageDialog(
				self,
				doc,
				_("%s Documentation") % name,
				style=wx.OK | wx.ICON_EXCLAMATION | wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
			)
			dlg.CenterOnParent(wx.BOTH)
			dlg.ShowModal()
		else:
			wx.MessageBox(
				_(
					"No documentation!\n Please define the documentation of the model %s in the header of its python file."
				)
				% name,
				_("%s Documentation") % name,
				wx.OK | wx.ICON_INFORMATION,
			)

	###
	def OnLibDocumentation(self, evt):
		"""Display the lib's documentation on miniFrame."""

		item = self.GetSelection()
		path = self.GetItemPyData(item)
		name = self.GetItemText(item)

		### Path of the lib
		doc = f"Path: {path}"

		### Add maccabe complexity measure
		doc += "".join([_("\n\n MacCabe Complexity: %f") % self.MetricDico[item]["mcc"]])

		### Add maccabe complexity measure
		doc += "".join([_("\n\n Size (bytes): %d") % self.MetricDico[item]["size"]])

		dlg = wx.lib.dialogs.ScrolledMessageDialog(
			self,
			doc,
			_("%s Documentation") % name,
			style=wx.OK | wx.ICON_EXCLAMATION | wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)
		dlg.CenterOnParent(wx.BOTH)
		dlg.ShowModal()

	###
	def OnInfo(self, event):
		"""Information about the Libraries Import Manager."""
		wx.MessageBox(
			_(
				"Libraries Import Manager.\nYou can import, refresh or upgrade libraries.\nDefault libraries directory is %s."
			)
			% (DOMAIN_PATH)  # type: ignore  # noqa: F821
		) 
