# -*- coding: utf-8 -*-  # noqa: UP009


import wx
import os
import sys
import webbrowser
import threading
from tempfile import gettempdir
from traceback import format_exception
import inspect
from wx.lib.mixins.listctrl import ListCtrlAutoWidthMixin, ColumnSorterMixin

from Utilities import getTopLevelWindow, load_and_resize_image


_ = wx.GetTranslation


from Utilities import GetMails, getInstance
import Components


class VirtualList(wx.ListCtrl, ListCtrlAutoWidthMixin, ColumnSorterMixin):
	"""Virtual List of devs model checking"""

	def __init__(self, parent, D):
		wx.ListCtrl.__init__(
			self, parent, -1, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_HRULES | wx.LC_VRULES
		)

		self.parent = parent

		# Image list
		self.il = wx.ImageList(16, 16)
		self.sm_up = self.il.Add(wx.ArtProvider.GetBitmap(wx.ART_GO_UP, wx.ART_TOOLBAR, (16, 16)))
		self.sm_dn = self.il.Add(wx.ArtProvider.GetBitmap(wx.ART_GO_DOWN, wx.ART_TOOLBAR, (16, 16)))
		self.idx1 = self.il.Add(
			wx.ArtProvider.GetBitmap(wx.ART_CROSS_MARK, wx.ART_TOOLBAR, (16, 16))
		)
		self.idx2 = self.il.Add(
			wx.ArtProvider.GetBitmap(wx.ART_TICK_MARK, wx.ART_TOOLBAR, (16, 16))
		)
		self.SetImageList(self.il, wx.IMAGE_LIST_SMALL)

		# Colonnes
		self.InsertColumn(0, _("Name"), wx.LIST_FORMAT_CENTRE, width=120)
		self.InsertColumn(1, _("Error"), wx.LIST_FORMAT_CENTRE, width=400)
		self.InsertColumn(2, _("Line"), wx.LIST_FORMAT_CENTRE, width=70)
		self.InsertColumn(3, _("Authors"), wx.LIST_FORMAT_CENTRE, width=80)
		self.InsertColumn(4, _("Path"), wx.LIST_FORMAT_CENTRE, width=160)
		self.InsertColumn(5, _("Deep Check"), wx.LIST_FORMAT_CENTRE, width=180)

		# Data
		self.itemDataMap = D
		self.itemIndexMap = list(D.keys())
		self.SetItemCount(len(D))

		# Mixins
		ListCtrlAutoWidthMixin.__init__(self)
		ColumnSorterMixin.__init__(self, self.GetColumnCount())

		# Sort by column 2
		self.SortListItems(2, 0)

		# Events
		self.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnItemSelected)
		self.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnItemActivated)
		self.Bind(wx.EVT_LIST_ITEM_DESELECTED, self.OnItemDeselected)
		self.Bind(wx.EVT_LIST_COL_CLICK, self.OnColClick)
		self.Bind(wx.EVT_LEFT_DCLICK, self.OnDoubleClick)
		self.Bind(wx.EVT_LEFT_DOWN, self.OnClick)
		self.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self.OnRightClick)

		self.currentItem = 0
		self.on_selection_changed = None

	def GetListCtrl(self):
		"""Requis par ColumnSorterMixin"""
		return self

	def GetSortImages(self):
		"""Requis par ColumnSorterMixin"""
		return (self.sm_dn, self.sm_up)

	def OnColClick(self, event):
		event.Skip()

	def OnClick(self, event):
		# Deselect all items
		for x in range(self.GetItemCount()):
			self.Select(x, False)

		# Get selected item position
		x, y = event.GetPosition()
		row, _ = self.HitTest((x, y))

		if row >= 0:
			self.currentItem = row
			self.Select(row)
			self._NotifySelectionChanged()
			model_name = self.getColumnText(row, 0)
			path = self.getColumnText(row, 4)

			tempdir = os.path.realpath(gettempdir())

			if tempdir in os.path.dirname(path):
				from AttributeEditor import AttributeEditor

				mainW = getTopLevelWindow()
				canvas = mainW.nb2.GetCurrentPage()
				diagram = canvas.GetDiagram()
				f = AttributeEditor(
					canvas.GetParent(), wx.NewIdRef(), diagram.GetShapeByLabel(model_name), canvas
				)
				f.Show()

	def _NotifySelectionChanged(self):
		"""Notify the owning frame that the selected row changed."""
		callback = getattr(self, "on_selection_changed", None)
		if callable(callback):
			callback()

	def OnItemSelected(self, event):
		self.currentItem = event.Index
		self._NotifySelectionChanged()
		event.Skip()

	def OnRightClick(self, event):
		line_number = self.getColumnText(self.currentItem, 2)

		if line_number != "":
			menu = wx.Menu()

			edit = wx.MenuItem(menu, wx.NewIdRef(), _("Edit"), _("Edit the source code"))
			edit.SetBitmap(load_and_resize_image("edit.png"))
			report = wx.MenuItem(
				menu, wx.NewIdRef(), _("Report"), _("Report error by mail to the author")
			)
			report.SetBitmap(load_and_resize_image("mail.png"))

			menu.Append(edit)
			menu.Append(report)

			menu.Bind(wx.EVT_MENU, self.OnEditor, id=edit.GetId())
			menu.Bind(wx.EVT_MENU, self.OnReport, id=report.GetId())

			self.PopupMenu(menu, event.GetPoint())
			menu.Destroy()

	def OnEditor(self, event):
		self.OnDoubleClick(event)

	def OnReport(self, event):
		info = self.getColumnText(self.currentItem, 1)
		line = self.getColumnText(self.currentItem, 2)
		mails_list = eval(self.getColumnText(self.currentItem, 3))
		python_path = self.getColumnText(self.currentItem, 4)

		model_name = os.path.basename(python_path)

		mailto = mails_list[0] if mails_list else ""
		cc = ""
		for mail in mails_list[1:]:
			cc += f"{mail},"

		body = _("Dear DEVSimPy developers, \n Error in %s, line %s :\n %s") % (
			model_name,
			line,
			info,
		)
		subject = _("Error in %s DEVSimPy model") % (model_name)
		webbrowser.open_new(f"mailto:{mailto}?subject={subject}&cc={cc}&body={body}")

	def OnItemDeselected(self, event):
		line_number = self.getColumnText(self.currentItem, 2)
		python_path = self.getColumnText(self.currentItem, 4)

		if line_number != "":
			devs = getInstance(Components.GetClass(python_path))
			if not isinstance(devs, tuple):
				self.SetItemImage(self.currentItem, self.idx2)

	def OnDoubleClick(self, event):
		line_number = self.getColumnText(self.currentItem, 2)
		python_path = self.getColumnText(self.currentItem, 4)

		if line_number != "":
			devscomp = Components.DEVSComponent()
			devscomp.setDEVSPythonPath(python_path)

			editor_frame = Components.DEVSComponent.OnEditor(devscomp, event)
			if editor_frame:
				nb = editor_frame.GetNoteBook()
				page = nb.GetCurrentPage()
				pos = int(line_number)
				page.GotoLine(pos)

		event.Skip()

	def OnItemActivated(self, event):
		self.currentItem = event.Index
		self._NotifySelectionChanged()
		event.Skip()

	def getColumnText(self, index, col):
		item = self.GetItem(index, col)
		try:
			return item.GetItemLabelText()
		except Exception:
			return item.GetText()

	def OnGetItemText(self, item, col):
		index = self.itemIndexMap[item]
		if col < len(self.itemDataMap[index]):
			s = str(self.itemDataMap[index][col])
		else:
			s = ""
		return s

	def OnGetItemImage(self, item):
		index = self.itemIndexMap[item]
		data = self.itemDataMap[index][2]

		if data == "":
			return self.idx2
		else:
			return self.idx1

	def SortItems(self, sorter):
		items = list(self.itemDataMap.keys())
		items.sort()
		self.itemIndexMap = items
		self.Refresh()


def _as_count(value):
	"""Return ``value`` as a non-negative integer."""
	try:
		return max(0, int(value))
	except (TypeError, ValueError):
		return 0


def _model_info_from_block(block):
	"""Return the atomic model description of a DEVSimPy code block."""
	label = str(getattr(block, "label", "") or "")
	python_path = str(getattr(block, "python_path", "") or "")
	archive = ""
	parent = os.path.dirname(python_path)

	if parent and parent.lower().endswith(".amd") and os.path.isfile(parent):
		archive = parent
	else:
		model_path = str(getattr(block, "model_path", "") or "")
		if model_path.lower().endswith(".amd") and os.path.isfile(model_path):
			archive = model_path

	raw_args = getattr(block, "args", None)
	args = dict(raw_args) if isinstance(raw_args, dict) else {}

	return {
		"label": label,
		"python_path": python_path,
		"archive": archive,
		"inputs": _as_count(getattr(block, "input", 0)),
		"outputs": _as_count(getattr(block, "output", 0)),
		"args": args,
	}


def collect_atomic_model_infos(container, _visited=None):
	"""Return the atomic model descriptions found in ``container`` recursively."""
	infos = []

	if container is None:
		return infos

	if _visited is None:
		_visited = set()

	if id(container) in _visited:
		return infos

	_visited.add(id(container))

	try:
		from Container import CodeBlock, ContainerBlock
	except Exception:
		return infos

	shape_list = getattr(container, "GetShapeList", None)

	if not callable(shape_list):
		return infos

	for shape in list(shape_list() or []):
		if isinstance(shape, CodeBlock):
			infos.append(_model_info_from_block(shape))
		elif isinstance(shape, ContainerBlock):
			infos.extend(collect_atomic_model_infos(shape, _visited))

	return infos


class CheckerGUI(wx.Frame):
	"""Class which report the code checking of python file"""

	def __init__(self, parent, title, D):
		wx.Frame.__init__(
			self, parent, wx.NewIdRef(), title, size=(1100, 700), style=wx.DEFAULT_FRAME_STYLE
		)

		icon = wx.Icon()
		icon.CopyFromBitmap(load_and_resize_image("check_master.png"))
		self.SetIcon(icon)

		self.parent = parent
		self._error_map = D if isinstance(D, dict) else {}
		self.fullData = D
		self.diagram = None
		self.deep_results = {}
		self._results_by_path = {}
		self._preview_structures = {}
		self._deep_check_running = False

		# Create toolbar with search control
		self.toolbar = self.CreateToolBar()
		self.search_ctrl = wx.SearchCtrl(self.toolbar, style=wx.TE_PROCESS_ENTER, size=(200, -1))
		self.search_ctrl.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, self.OnSearch)
		self.search_ctrl.Bind(wx.EVT_TEXT_ENTER, self.OnSearch)
		self.toolbar.AddControl(self.search_ctrl)
		self.toolbar.Realize()

		# Main panel pour un meilleur contrôle visuel
		panel = wx.Panel(self)

		# Prepare dictionary - IMPORTANT: créer la liste APRÈS le panel
		try:
			self.list = self.getList(D, panel)
		except Exception:
			self.list = VirtualList(panel, D if isinstance(D, dict) else {})
			self.fullData = getattr(self.list, "itemDataMap", {})
			sys.stdout.write(
				_("Alone mode for CheckerGUI: List of plugins is not generated from a diagram.\n")
			)

		self._AttachList(self.list)

		# Detail panel: simulation log and Experimental Frame preview
		self.details = wx.Notebook(panel)
		log_page = wx.Panel(self.details)
		log_sizer = wx.BoxSizer(wx.VERTICAL)
		self.log_ctrl = wx.TextCtrl(
			log_page, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL
		)
		log_sizer.Add(self.log_ctrl, 1, wx.EXPAND | wx.ALL, 4)
		log_page.SetSizer(log_sizer)
		self.details.AddPage(log_page, _("Simulation log"))

		preview_page = wx.Panel(self.details)
		preview_sizer = wx.BoxSizer(wx.VERTICAL)
		self.preview_panel = None

		try:
			from CoupledStructurePreview import StructurePreviewPanel

			self.preview_panel = StructurePreviewPanel(preview_page)
			self.preview_panel.SetMessage(
				_(
					"Run a deep check or use 'Preview Experimental Frame' to display "
					"the Experimental Frame of the selected model."
				)
			)
			preview_sizer.Add(self.preview_panel, 1, wx.EXPAND | wx.ALL, 4)
		except Exception as error:
			preview_sizer.Add(
				wx.StaticText(
					preview_page,
					label=_("Experimental Frame preview unavailable: %s") % error,
				),
				1,
				wx.EXPAND | wx.ALL,
				4,
			)

		preview_page.SetSizer(preview_sizer)
		self.details.AddPage(preview_page, _("Experimental Frame"))

		# Sizers
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		listSizer = wx.BoxSizer(wx.VERTICAL)

		# Liste prend tout l'espace disponible
		listSizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 5)

		# Barre de boutons - BoxSizer horizontal pour tous les boutons
		buttonSizer = wx.BoxSizer(wx.HORIZONTAL)

		# Boutons personnalisés à gauche
		update_btn = wx.Button(panel, wx.ID_REFRESH, _("Update"))
		update_btn.SetBitmap(wx.ArtProvider.GetBitmap(wx.ART_REDO, wx.ART_BUTTON))

		export_btn = wx.Button(panel, wx.NewIdRef(), _("Export"))
		export_btn.SetBitmap(wx.ArtProvider.GetBitmap(wx.ART_FILE_SAVE_AS, wx.ART_BUTTON))

		self.deep_check_btn = wx.Button(panel, wx.NewIdRef(), _("Deep Check"))
		self.deep_check_btn.SetBitmap(
			wx.ArtProvider.GetBitmap(wx.ART_EXECUTABLE_FILE, wx.ART_BUTTON)
		)

		self.preview_btn = wx.Button(panel, wx.NewIdRef(), _("Preview Experimental Frame"))
		self.store_ef_checkbox = wx.CheckBox(panel, label=_("Store Experimental Frame in .amd"))

		buttonSizer.Add(update_btn, 0, wx.ALL, 5)
		buttonSizer.Add(export_btn, 0, wx.ALL, 5)
		buttonSizer.Add(self.deep_check_btn, 0, wx.ALL, 5)
		buttonSizer.Add(self.preview_btn, 0, wx.ALL, 5)
		buttonSizer.Add(self.store_ef_checkbox, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)

		# Espace flexible pour pousser les boutons OK/Close à droite
		buttonSizer.AddStretchSpacer(1)

		# Boutons standards à droite avec StdDialogButtonSizer
		stdButtonSizer = wx.StdDialogButtonSizer()

		ok_btn = wx.Button(panel, wx.ID_OK, _("OK"))
		ok_btn.SetDefault()
		close_btn = wx.Button(panel, wx.ID_CLOSE, _("Close"))

		stdButtonSizer.AddButton(close_btn)
		stdButtonSizer.AddButton(ok_btn)
		stdButtonSizer.SetAffirmativeButton(ok_btn)
		stdButtonSizer.SetCancelButton(close_btn)
		stdButtonSizer.Realize()

		buttonSizer.Add(stdButtonSizer, 0, wx.ALL, 5)

		# Assemblage final
		mainSizer.Add(listSizer, 2, wx.EXPAND)
		mainSizer.Add(self.details, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)
		mainSizer.Add(buttonSizer, 0, wx.EXPAND | wx.ALL, 10)

		panel.SetSizer(mainSizer)

		self.Center()
		self.CreateStatusBar(1)

		# Events
		self.Bind(wx.EVT_BUTTON, self.OnClose, id=wx.ID_CLOSE)
		self.Bind(wx.EVT_BUTTON, self.OnOK, id=wx.ID_OK)
		self.Bind(wx.EVT_BUTTON, self.OnUpdate, id=wx.ID_REFRESH)
		self.Bind(wx.EVT_BUTTON, self.OnExport, id=export_btn.GetId())
		self.Bind(wx.EVT_BUTTON, self.OnDeepCheck, id=self.deep_check_btn.GetId())
		self.Bind(
			wx.EVT_BUTTON,
			self.OnPreviewExperimentalFrame,
			id=self.preview_btn.GetId(),
		)

		self.UpdateDetails()

	def OnSearch(self, event):
		"""Recherche et filtre dans la liste"""
		search_text = self.search_ctrl.GetValue().lower().strip()

		if not search_text:
			# Si recherche vide, restaurer toutes les données
			self.list.itemDataMap = dict(self.fullData)
			self.list.itemIndexMap = list(self.fullData.keys())
			self.list.SetItemCount(len(self.fullData))
		else:
			# Filtrer les données selon le texte recherché
			filtered_data = {}
			for key, value in self.fullData.items():
				# Recherche dans toutes les colonnes
				name = str(value[0]).lower() if len(value) > 0 else ""
				error = str(value[1]).lower() if len(value) > 1 else ""
				line = str(value[2]).lower() if len(value) > 2 else ""
				authors = str(value[3]).lower() if len(value) > 3 else ""
				path = str(value[4]).lower() if len(value) > 4 else ""
				status = str(value[5]).lower() if len(value) > 5 else ""

				# Si le texte recherché est trouvé dans n'importe quelle colonne
				if (
					search_text in name
					or search_text in error
					or search_text in line
					or search_text in authors
					or search_text in path
					or search_text in status
				):
					filtered_data[key] = value

			# Réindexer les résultats filtrés
			new_data = dict(zip(range(len(filtered_data)), filtered_data.values()))

			# Mettre à jour la liste
			self.list.itemDataMap = new_data
			self.list.itemIndexMap = list(new_data.keys())
			self.list.SetItemCount(len(new_data))

		# Rafraîchir l'affichage
		self.list.Refresh()

	def _AttachList(self, list_ctrl):
		"""Connect the list selection events to the detail panel."""
		list_ctrl.on_selection_changed = self.UpdateDetails

	def _ReplaceList(self, new_list):
		"""Replace the current list widget in the panel sizer."""
		panel = self.list.GetParent()
		old_list = self.list
		self.list = new_list
		self._AttachList(new_list)

		sizer = panel.GetSizer()
		if sizer is not None:
			listSizer = sizer.GetItem(0).GetSizer()
			if listSizer is not None:
				listSizer.Hide(0)
				listSizer.Remove(0)
				listSizer.Add(new_list, 1, wx.EXPAND | wx.ALL, 5)

		old_list.Destroy()
		panel.Layout()

	def _IsBlockKey(self, key):
		"""Return True when ``key`` looks like a DEVSimPy block."""
		return hasattr(key, "label") and hasattr(key, "python_path")

	def _NormalizeRow(self, row):
		"""Pad a row so that it has one value per column."""
		values = list(row) if isinstance(row, (tuple, list)) else [str(row)]
		while len(values) < 6:
			values.append("")
		return tuple(values[:6])

	def _RowForBlock(self, block, error):
		"""Return the row describing ``block`` and its constructor error."""
		tempdir = os.path.realpath(gettempdir())
		label = str(getattr(block, "label", "") or "")
		python_path = str(getattr(block, "python_path", "") or "")

		try:
			from Container import CodeBlock, ContainerBlock

			is_code_block = isinstance(block, CodeBlock)
			is_container = isinstance(block, ContainerBlock)
		except Exception:
			is_code_block = not hasattr(block, "GetShapeList")
			is_container = not is_code_block

		if is_container and not is_code_block and error is None:
			return None

		if tempdir in os.path.dirname(python_path):
			return (label, _("Temporary python file!"), "", "", python_path, "")

		status = self._status_text_for(label, python_path)

		if not error:
			return (label, "", "", [], python_path, status)

		line_number = ""

		try:
			typ, val, tb = error
			list_exc = format_exception(typ, val, tb)
			list_exc.reverse()
			path = ""

			for entry in list_exc:
				if "line " in entry:
					path, line = entry.split(",")[0:2]
					break

			if path:
				traceback_path = str(path.split(" ")[-1].strip())[1:-1]
				line_number = line.split(" ")[-1].strip() if line else ""
			else:
				traceback_path = python_path

			module = Components.BlockFactory.GetModule(traceback_path)
			doc = module.__doc__ or ""
			mails = GetMails(doc) if inspect.ismodule(module) else []

			return (label, str(val), line_number, mails, traceback_path, status)
		except Exception:
			return (label, str(error), line_number, [], python_path, status)

	def _BuildRows(self):
		"""Build the rows shown in the list from errors, diagram and results."""
		error_map = self._error_map if isinstance(self._error_map, dict) else {}
		block_keys = [key for key in error_map if self._IsBlockKey(key)]

		### Standalone mode: the caller already provided display rows (tests).
		if error_map and not block_keys:
			return [self._NormalizeRow(value) for value in error_map.values()]

		rows = []
		seen = set()

		for block, error in error_map.items():
			if not self._IsBlockKey(block):
				continue

			row = self._RowForBlock(block, error)
			if row is None:
				continue

			rows.append(row)
			seen.add((str(row[0]), str(row[4])))
			seen.add(str(getattr(block, "python_path", "") or ""))

		if self.diagram is not None:
			for info in self.GetAtomicModelInfos():
				label = str(info.get("label") or "")
				path = str(info.get("python_path") or "")

				if (label, path) in seen or path in seen:
					continue

				rows.append(
					(label, "", "", [], path, self._status_text_for(label, path))
				)
				seen.add((label, path))

		return rows

	def getList(self, D, parent=None):
		"""Return the VirtualList displaying ``D`` and the diagram atomic models."""
		if parent is None:
			parent = self

		if D is not None:
			self._error_map = D if isinstance(D, dict) else {}

		rows = self._BuildRows()
		data_dict = dict(enumerate(rows))
		self.fullData = data_dict
		return VirtualList(parent, data_dict)

	def OnUpdate(self, evt):
		if self.diagram is None:
			sys.stdout.write(_("Call the SetDiagram method to define the diagram object."))
			return

		D = self.diagram.DoCheck()
		self._error_map = D if isinstance(D, dict) else {}
		self.deep_results.clear()
		self._results_by_path.clear()
		self._preview_structures.clear()

		panel = self.list.GetParent()
		L = self.getList(self._error_map, panel)

		if isinstance(L, VirtualList):
			self._ReplaceList(L)
			self.search_ctrl.SetValue("")
			self.log_ctrl.SetValue("")
			if self.preview_panel is not None:
				self.preview_panel.SetMessage(
					_(
						"Run a deep check or use 'Preview Experimental Frame' to display "
						"the Experimental Frame of the selected model."
					)
				)
			self.UpdateDetails()
		else:
			sys.stdout.write(_("List not updated!"))

	def _status_text_for(self, label, path):
		result = self.GetDeepCheckResult(label, path)
		if result is None:
			return ""
		return self._FormatResultStatus(result)

	@staticmethod
	def _FormatResultStatus(result):
		if not result:
			return ""
		if result.get("success"):
			text = _("OK")
			if result.get("cache") == "hit":
				text += _(" (cache)")
			elif result.get("used_ai"):
				text += _(" (AI)")
			return text
		status = str(result.get("status") or "")
		if status == "timeout":
			return _("Timeout")
		return _("Failed") if not status else _("Failed (%s)") % status

	def GetDeepCheckResult(self, label, path):
		"""Return the deep check result of the selected atomic model."""
		label_text = str(label or "")
		path_text = str(path or "")
		result = self.deep_results.get((label_text, path_text))

		if result is not None:
			return result

		if path_text:
			result = self._results_by_path.get(path_text)
			if result is not None:
				return result

		for (result_label, _result_path), candidate in self.deep_results.items():
			if result_label == label_text:
				return candidate

		return None

	def _SelectedModel(self):
		"""Return the ``(label, path)`` pair of the selected row."""
		try:
			current = getattr(self.list, "currentItem", -1)
			if current is not None and 0 <= current < self.list.GetItemCount():
				return (
					self.list.getColumnText(current, 0),
					self.list.getColumnText(current, 4),
				)
		except Exception:
			return "", ""
		return "", ""

	def GetAtomicModelInfos(self):
		"""Return all atomic model descriptions reachable from the frame."""
		infos = []
		seen = set()

		if self.diagram is not None:
			for info in collect_atomic_model_infos(self.diagram):
				key = (info.get("label"), info.get("python_path"))
				if key not in seen:
					seen.add(key)
					infos.append(info)

		if not infos:
			for key in self._error_map or {}:
				if not self._IsBlockKey(key):
					continue
				info = _model_info_from_block(key)
				model_key = (info.get("label"), info.get("python_path"))
				if model_key not in seen:
					seen.add(model_key)
					infos.append(info)

		return infos

	def _UpdateStatusColumn(self, label, path, status):
		"""Update the deep-check status column of the matching row(s)."""
		label_text = str(label or "")
		path_text = str(path or "")
		mappings = [self.list.itemDataMap]

		if self.fullData is not self.list.itemDataMap:
			mappings.append(self.fullData)

		for mapping in mappings:
			for key, row in list(mapping.items()):
				if not isinstance(row, (tuple, list)) or len(row) < 5:
					continue
				if (str(row[0]) == label_text and str(row[4]) == path_text) or (
					path_text and str(row[4]) == path_text
				):
					values = list(row) + [""] * max(0, 6 - len(row))
					values[5] = str(status)
					mapping[key] = tuple(values)

		self.list.Refresh()

	def _MarkDeepCheckRunning(self, model_infos):
		for info in model_infos:
			self._UpdateStatusColumn(
				info.get("label", ""), info.get("python_path", ""), _("Running...")
			)
		if hasattr(self, "log_ctrl"):
			self.log_ctrl.SetValue(_("Deep check in progress..."))

	def _StoreDeepCheckResults(self, results):
		for result in results or []:
			label = str(result.get("label") or "")
			path = str(result.get("python_path") or "")
			self.deep_results[(label, path)] = result
			if path:
				self._results_by_path[path] = result
			self._UpdateStatusColumn(label, path, self._FormatResultStatus(result))

		self.UpdateDetails()
		results = results or []
		succeeded = sum(1 for result in results if result.get("success"))
		self.SetStatusText(
			_("Deep check finished: %d/%d model(s) simulated successfully.")
			% (succeeded, len(results))
		)

	def _RunOnUi(self, callback, *args):
		"""Run ``callback`` on the GUI thread."""
		if threading.current_thread() is threading.main_thread():
			callback(*args)
		else:
			wx.CallAfter(callback, *args)

	def RunDeepCheck(
		self,
		model_infos=None,
		duration=None,
		timeout=None,
		store_ef=None,
		max_workers=None,
		use_ai=True,
		progress=None,
		kernel=None,
		strategy=None,
	):
		"""Deep check atomic models in parallel worker processes.

		This method can be called synchronously (tests, scripts) or from a
		background thread (the GUI action uses a worker thread). UI updates are
		marshalled to the GUI thread when necessary.
		"""
		import AtomicModelValidator as validator

		if model_infos is None:
			model_infos = self.GetAtomicModelInfos()

		model_infos = [
			dict(info) for info in (model_infos or []) if isinstance(info, dict)
		]

		if not model_infos:
			self._RunOnUi(self.SetStatusText, _("No atomic model to check."))
			return []

		if duration is None:
			duration = validator.DEFAULT_DURATION
		if timeout is None:
			timeout = validator.DEFAULT_TIMEOUT
		if store_ef is None:
			try:
				store_ef = bool(self.store_ef_checkbox.GetValue())
			except Exception:
				store_ef = False

		self._RunOnUi(self._MarkDeepCheckRunning, model_infos)

		def notify(**kwargs):
			message = str(kwargs.get("message") or "")
			if callable(progress):
				try:
					progress(**kwargs)
				except TypeError:
					progress(kwargs.get("label", ""), message)
			if message:
				self._RunOnUi(self.SetStatusText, message)

		results = validator.run_deep_checks(
			model_infos,
			duration=duration,
			timeout=timeout,
			store_ef=bool(store_ef),
			max_workers=max_workers,
			kernel=kernel,
			strategy=strategy,
			progress=notify,
			use_ai=use_ai,
		)
		self._RunOnUi(self._StoreDeepCheckResults, results)
		return results

	def OnDeepCheck(self, event=None):
		"""Run the deep check of all atomic models in background processes."""
		if self._deep_check_running:
			return

		model_infos = self.GetAtomicModelInfos()
		if not model_infos:
			self.SetStatusText(_("No atomic model to check."))
			return

		try:
			store_ef = bool(self.store_ef_checkbox.GetValue())
		except Exception:
			store_ef = False

		self._deep_check_running = True
		self.deep_check_btn.Enable(False)
		self.SetStatusText(_("Deep check running in parallel processes..."))

		def worker():
			try:
				self.RunDeepCheck(model_infos, store_ef=store_ef)
			except Exception as error:
				wx.CallAfter(self._OnDeepCheckFailed, error)
			else:
				wx.CallAfter(self._OnDeepCheckFinished)

		threading.Thread(
			target=worker,
			name="AtomicModelDeepCheck",
			daemon=True,
		).start()

	def _OnDeepCheckFinished(self):
		self._deep_check_running = False
		try:
			self.deep_check_btn.Enable(True)
		except Exception:  # noqa: S110
			pass

	def _OnDeepCheckFailed(self, error):
		self._deep_check_running = False
		try:
			self.deep_check_btn.Enable(True)
		except Exception:  # noqa: S110
			pass
		message = _("Deep check failed: %s") % error
		self.SetStatusText(message)
		if hasattr(self, "log_ctrl"):
			self.log_ctrl.SetValue(message)

	def _PreviewStructureFor(self, label, path):
		result = self.GetDeepCheckResult(label, path)
		if result is not None and result.get("structure"):
			return result["structure"]
		return self._preview_structures.get(str(path or ""))

	def _EnsurePreviewStructure(self, label, path):
		structure = self._PreviewStructureFor(label, path)
		if structure is not None:
			return structure

		info = None
		for candidate in self.GetAtomicModelInfos():
			if candidate.get("python_path") == path and path:
				info = candidate
				break
			if candidate.get("label") == label and label:
				info = candidate
				break

		if info is None and path:
			info = {
				"label": label or os.path.splitext(os.path.basename(path))[0],
				"python_path": path,
				"archive": "",
				"inputs": 0,
				"outputs": 0,
				"args": {},
			}

		if info is None:
			return None

		import AtomicModelValidator as validator

		metadata = validator.cached_experimental_frame(info)
		if metadata:
			components = metadata.get("ef_components")
		else:
			components = validator.deterministic_experimental_frame_components()

		structure = validator.build_experimental_frame_structure(info, components)
		self._preview_structures[str(path or label or "")] = structure
		return structure

	def OnPreviewExperimentalFrame(self, event=None):
		"""Display the temporary Experimental Frame of the selected model."""
		label, path = self._SelectedModel()

		if not label and not path:
			infos = self.GetAtomicModelInfos()
			if infos:
				label = str(infos[0].get("label") or "")
				path = str(infos[0].get("python_path") or "")

		if not label and not path:
			self.SetStatusText(_("No atomic model to preview."))
			return None

		try:
			structure = self._EnsurePreviewStructure(label, path)
		except Exception as error:
			message = _("Could not build Experimental Frame: %s") % error
			if self.preview_panel is not None:
				self.preview_panel.SetMessage(message)
			self.SetStatusText(message)
			return None

		if structure is None:
			message = _("No Experimental Frame available for '%s'.") % label
			if self.preview_panel is not None:
				self.preview_panel.SetMessage(message)
			self.SetStatusText(message)
			return None

		if self.preview_panel is not None:
			self.preview_panel.SetStructure(structure)
		if hasattr(self, "details"):
			self.details.SetSelection(1)
		self.SetStatusText(_("Experimental Frame preview for '%s' (temporary).") % label)
		return structure

	def UpdateDetails(self):
		"""Show the simulation log and Experimental Frame of the selected row."""
		label, path = self._SelectedModel()

		if not label and not path:
			if hasattr(self, "log_ctrl"):
				self.log_ctrl.SetValue(
					_("Select a model to display its simulation log.")
				)
			if getattr(self, "preview_panel", None) is not None:
				self.preview_panel.SetMessage(_("No model selected."))
			return

		result = self.GetDeepCheckResult(label, path)
		if result is None:
			self.log_ctrl.SetValue(
				_(
					"No deep check result for '%s'.\nUse the 'Deep Check' button "
					"to simulate the atomic model inside an Experimental Frame."
				)
				% label
			)
		else:
			self.log_ctrl.SetValue(str(result.get("log") or ""))

		structure = self._PreviewStructureFor(label, path)
		if self.preview_panel is not None:
			if structure:
				self.preview_panel.SetStructure(structure)
			elif result is not None:
				error = result.get("error") or result.get("status") or ""
				self.preview_panel.SetMessage(
					_("No Experimental Frame available: %s") % error
				)
			else:
				self.preview_panel.SetMessage(
					_("No Experimental Frame displayed for '%s'.") % label
				)

	def OnExport(self, event):
		"""Exporter la liste vers un fichier texte"""
		with wx.FileDialog(
			self,
			_("Save errors as..."),
			wildcard="Text files (*.txt)|*.txt",
			style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		) as fileDialog:
			if fileDialog.ShowModal() == wx.ID_CANCEL:
				return

			pathname = fileDialog.GetPath()
			try:
				with open(pathname, "w", encoding="utf-8") as f:
					for i in range(self.list.GetItemCount()):
						name = self.list.getColumnText(i, 0)
						error = self.list.getColumnText(i, 1)
						line = self.list.getColumnText(i, 2)
						status = (
							self.list.getColumnText(i, 5)
							if self.list.GetColumnCount() > 5
							else ""
						)
						text = f"{name}: {error} (Line: {line})"
						if status:
							text += f" [{status}]"
						f.write(text + "\n")
			except OSError:
				wx.LogError(f"Cannot save current data in file '{pathname}'.")

	def SetDiagram(self, diagram):
		"""Attach the checked diagram and display all of its atomic models."""
		self.diagram = diagram

		if diagram is None:
			return

		panel = self.list.GetParent()
		L = self.getList(self._error_map, panel)

		if isinstance(L, VirtualList):
			self._ReplaceList(L)
			self.UpdateDetails()

	def OnClose(self, evt):
		self.Close()

	def OnOK(self, evt):
		self.Close()


if __name__ == "__main__":

	import subprocess
	
	test_file = "test_checkergui.py"

	args = sys.argv[1:]

	if args and args != ["--autoclose"]:
		raise ValueError("Only --autoclose is supported")

	subprocess.call(
		[
			sys.executable,
			os.path.join(
				os.path.dirname(os.path.dirname(__file__)),
				"tests",
				test_file,
			),
			*args,
		]
	)
