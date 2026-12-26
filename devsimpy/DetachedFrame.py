# -*- coding: utf-8 -*- # noqa: UP009

"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# DetachedFrame.py ---
#                     --------------------------------
#                        Copyright (c) 2018
#                       Laurent CAPOCCHI
#                      University of Corsica
#                     --------------------------------
# Version 1.0                                        last modified: 03/07/18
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

import sys
import builtins
import wx

_ = wx.GetTranslation

wx.ST_SIZEGRIP = wx.STB_SIZEGRIP

import Container
from DiagramLayout import compute_autolayout
import Menu
import PrintOut
from Utilities import CreateToolBarTool, FixedList, getTopLevelWindow

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# CLASS DEFIINTION
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


class DetachedFrame(wx.Frame, PrintOut.Printable):
	"""Detached Frame including a diagram."""

	def __init__(self, parent=None, ID=wx.NewIdRef(), title="", diagram=None, name=""):  # noqa: B008
		"""Constructor.

		@parent : window parent of the frame
		@ID : ID of the frame
		@title : title of the frame
		@diagram : diagram included in the canvas embedded in the frame
		@name : name of the frame
		"""

		### inherit call
		wx.Frame.__init__(
			self,
			parent,
			ID,
			title,
			wx.DefaultPosition,
			wx.Size(600, 450),
			name=name,
			style=wx.DEFAULT_FRAME_STYLE | wx.CLIP_CHILDREN,
		)

		self.default_style = self.GetWindowStyle()

		### local Copy
		self.title = title
		self.parent = parent
		self.diagram = diagram

		### current abstract level
		# =======================================================================
		if hasattr(diagram, "layers") and hasattr(diagram, "current_level"):
			level = diagram.layers[0].current_level
			self.diagram = diagram.layers[level]
		else:
			level = 0
			self.diagram = diagram
		# =======================================================================

		### Canvas Stuff -----------------------------------
		self.canvas = Container.ShapeCanvas(self, wx.NewIdRef(), name=title, diagram=self.diagram)
		self.canvas.scalex = 1.0
		self.canvas.scaley = 1.0

		self.transparent = wx.ALPHA_OPAQUE

		### ------------------------Diagram parent manager
		try:
			self.canvas.stockUndo = self.diagram.parent.stockUndo
			self.canvas.stockRedo = self.diagram.parent.stockRedo
		except Exception:  
			diagram.SetParent(self.canvas)
			self.canvas.stockUndo = FixedList(getattr(builtins, "NB_HISTORY_UNDO", 5))
			self.canvas.stockRedo = FixedList(getattr(builtins, "NB_HISTORY_UNDO", 5))
			self.canvas.ResetHistory()

		### Menu ToolBar
		toolbar = self.CreateToolBar()
		toolbar.SetToolBitmapSize((16, 16))

		if self.parent:
			self.toggle_list = getTopLevelWindow().toggle_list
		else:
			sys.stdout.write(_("Alone mode for DetachedFrame: Connector buttons are not binded\n"))
			self.toggle_list = [wx.NewIdRef() for i in range(7)]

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
				toolbar,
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
			Menu.ID_SAVE,
			"save.png",
			_("Save File: save the current diagram"),
			_("Save the current diagram"),
			client_data=self.canvas,
		)
		add_tool(
			Menu.ID_SAVEAS,
			"save_as.png",
			_("Save File As: save under a new name"),
			_("Save the diagram under a new name"),
			client_data=self.canvas,
		)

		toolbar.AddSeparator()

		### Edit and layout operations
		add_tool(
			wx.ID_UNDO,
			"undo.png",
			_("Undo: revert the last action"),
			_("Click to go back, hold to see history"),
			client_data=self.canvas,
		)
		add_tool(
			wx.ID_REDO,
			"redo.png",
			_("Redo: reapply the last undone action"),
			_("Click to go forward, hold to see history"),
			client_data=self.canvas,
		)
		add_tool(
			Menu.ID_AUTOLAYOUT_DIAGRAM,
			"autolayout.png",
			_("Autolayout: arrange blocks from connections"),
			_("Arrange diagram blocks automatically from their connections"),
			client_data=self.canvas,
		)

		toolbar.AddSeparator()

		### View operations
		add_tool(
			Menu.ID_ZOOMIN_DIAGRAM,
			"zoom+.png",
			_("Zoom +: enlarge the diagram"),
			_("Zoom in the diagram view"),
			client_data=self.canvas,
		)
		add_tool(
			Menu.ID_ZOOMOUT_DIAGRAM,
			"zoom-.png",
			_("Zoom -: reduce the diagram"),
			_("Zoom out of the diagram view"),
			client_data=self.canvas,
		)
		add_tool(
			Menu.ID_UNZOOM_DIAGRAM,
			"no_zoom.png",
			_("AnnuleZoom: reset zoom to normal size"),
			_("Restore the diagram to its normal size"),
			client_data=self.canvas,
		)

		toolbar.AddSeparator()

		### DEVS tools
		add_tool(
			Menu.ID_PRIORITY_DIAGRAM,
			"priority.png",
			_("Priority: edit execution order"),
			_("Set the execution priority of coupled models"),
		)
		add_tool(
			Menu.ID_CHECK_DIAGRAM,
			"check_master.png",
			_("Check: validate the diagram"),
			_("Check the current diagram for modeling errors"),
		)
		add_tool(
			Menu.ID_SIM_DIAGRAM,
			"simulation.png",
			_("Simulation: open the simulation dialog"),
			_("Open the simulation dialog for the current diagram"),
		)

		toolbar.AddSeparator()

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

		toolbar.AddSeparator()

		### Abstraction hierarchy controls
		if isinstance(diagram, Container.Diagram):
			level_label = wx.StaticText(toolbar, -1, _("Level "))
			level_label.SetToolTip(_("Abstraction level (0 = base diagram)"))
			self.spin = wx.SpinCtrl(
				toolbar, self.toggle_list[3], str(level), (55, 90), (50, -1), min=0, max=10
			)
			self.spin.SetToolTip(_("Select the abstraction level (0-10)"))

			toolbar.AddControl(level_label)
			toolbar.AddControl(self.spin)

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

			### update downward and upward button
			toolbar.EnableTool(ID_DOWNWARD, level != 0)
			toolbar.EnableTool(ID_UPWARD, level != 0)
			toolbar.AddSeparator()

		### Help button
		ID_DETACHED_INFO = self.toggle_list[6]
		add_tool(
			ID_DETACHED_INFO,
			"info.png",
			_("Help: open the DEVSimPy help"),
			_("Show the help for the detached diagram window"),
		)

		toolbar.EnableTool(wx.ID_UNDO, len(self.canvas.stockUndo) > 1)
		toolbar.EnableTool(wx.ID_REDO, len(self.canvas.stockRedo) > 0)
		toolbar.ToggleTool(self.toggle_list[0], 1)
		toolbar.Realize()
		self.SetToolBar(toolbar)

		### if Detached frame from block (container or Code)
		### save, save-as and simulation are disabled
		if not isinstance(self.parent, Container.ShapeCanvas):
			# toolbar.EnableTool(Menu.ID_SAVE, False)
			# toolbar.EnableTool(Menu.ID_SAVEAS, False)
			toolbar.EnableTool(Menu.ID_SIM_DIAGRAM, False)
			toolbar.EnableTool(Menu.ID_PRIORITY_DIAGRAM, not "PyPDEVS" in DEFAULT_DEVS_DIRNAME)  # type: ignore  # noqa: F821
		else:
			toolbar.EnableTool(Menu.ID_SAVEAS, False)

		### Call Printable constructor
		PrintOut.Printable.__init__(self, self.canvas)

		### vertical box
		vbox = wx.BoxSizer(wx.VERTICAL)
		# vbox.Add(toolbar, 0, wx.EXPAND, border = 5)
		vbox.Add(self.canvas, 1, wx.EXPAND, border=5)

		self.SetSizer(vbox)

		self.CenterOnParent()

		self.statusbar = self.CreateStatusBar(1, wx.ST_SIZEGRIP)
		self.statusbar.SetFieldsCount(3)
		self.statusbar.SetStatusWidths([-2, -5, -1])

		self.__binding()

	def __binding(self):
		"""Binding event.
		ClOSE event, IDLE event and MOVE event are binding here.
		All other event are binding in the main application thanks to general identifiers
		NB: ID are defined on the Menu.py file
		"""
		self.Bind(wx.EVT_CLOSE, self.OnClose)

		### Transparent management when the frame is moving
		self.Bind(wx.EVT_IDLE, self.OnIdle)
		self.Bind(wx.EVT_MOVE, self.OnMove)
		self.Bind(wx.EVT_TOOL, self.OnSaveFile, id=Menu.ID_SAVE)
		self.Bind(wx.EVT_TOOL, self.OnSaveAsFile, id=Menu.ID_SAVEAS)
		self.Bind(wx.EVT_TOOL, self.OnUndo, id=wx.ID_UNDO)
		self.Bind(wx.EVT_TOOL, self.OnRedo, id=wx.ID_REDO)
		self.Bind(wx.EVT_TOOL, self.OnAutoLayout, id=Menu.ID_AUTOLAYOUT_DIAGRAM)
		self.Bind(wx.EVT_CLOSE, self.OnClose)

	def OnAutoLayout(self, event):
		"""Arrange diagram blocks by their connection flow."""
		diagram = self.canvas.GetDiagram()
		blocks = [
			shape for shape in diagram.GetShapeList() if isinstance(shape, Container.Block)
		]
		if not blocks:
			return

		block_indexes = {block: index for index, block in enumerate(blocks)}
		connections = []
		for shape in diagram.GetShapeList():
			if not isinstance(shape, Container.ConnectionShape) or not shape.input or not shape.output:
				continue

			source = block_indexes.get(shape.input[0])
			target = block_indexes.get(shape.output[0])
			if source is not None and target is not None:
				connections.append((source, target))

		geometry = [
			(
				min(block.x),
				min(block.y),
				max(block.x) - min(block.x),
				max(block.y) - min(block.y),
			)
			for block in blocks
		]
		positions = compute_autolayout(geometry, connections)

		moved = False
		locked = 0
		for block, (x, y) in zip(blocks, positions):
			dx = x - min(block.x)
			dy = y - min(block.y)
			if not dx and not dy:
				continue
			if block.lock_flag:
				locked += 1
				continue

			block.move(dx, dy)
			moved = True

		if not moved:
			if locked:
				self.statusbar.SetStatusText(_("Locked blocks were not moved"), 0)
			return

		diagram.modify = True
		self.canvas.PushUndoState()
		self.canvas.Refresh()
		self.canvas.DiagramModified()
		if locked:
			self.statusbar.SetStatusText(_("Autolayout skipped locked blocks"), 0)

	def OnUndo(self, event):
		"""Undo the last operation of the detached diagram."""
		self.canvas.ApplyUndo()

	def OnRedo(self, event):
		"""Redo the last undone operation of the detached diagram."""
		self.canvas.ApplyRedo()

	def OnStayOnTop(self, event):
		"""Toggle the stay on top option of the detached frame."""

		if self.GetWindowStyle() == self.default_style:
			self.SetWindowStyle(wx.CLIP_CHILDREN | wx.STAY_ON_TOP)
		else:
			self.SetWindowStyle(self.default_style)

	def OnSaveFile(self, event):
		"""Save button has been clicked"""
		### OnSaveFile of the mainW is activated
		mainW = getTopLevelWindow()
		mainW.OnSaveFile(event)

	def OnSaveAsFile(self, event):
		"""Save button has been clicked"""

		### OnSaveAsFile of the mainW is activated
		self.diagram.modify = False
		Container.Block.OnExport(self.diagram, event)

	def OnMove(self, event):
		"""alpha manager"""
		if self.transparent == wx.ALPHA_OPAQUE:
			self.transparent = 140
			try:
				self.SetTransparent(self.transparent)
			except Exception:  
				sys.stdout.write(_("No transparency"))
		event.Skip()

	def OnIdle(self, event):
		"""alpha manager"""
		if self.transparent == 140:
			self.transparent = wx.ALPHA_OPAQUE
			try:
				self.SetTransparent(self.transparent)
			except Exception:  
				sys.stderr.write(_("No transparency"))
		event.Skip()

	def GetCanvas(self):
		"""Return the canvas"""
		return self.canvas

	def OnClose(self, event):
		"""Close event has been received."""
		canvas = self.GetCanvas()
		### bug fixe for windows since wx 4.0
		if sys.platform.startswith("win"):
			try:
				canvas.OnLeftDown(event)
				canvas.OnLeftUp(event)
			except Exception:  # noqa: S110
				pass

		canvas.Refresh()
		### Destroy the windows
		self.Destroy()

		event.Skip()
