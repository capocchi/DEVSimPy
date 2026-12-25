# -*- coding: utf-8 -*- # noqa: UP009

"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# WizardGUI.py ---
#                    --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 2.0                                        last modified: 09/25/26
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

from wx.adv import Wizard as wizmod

wizmod.EVT_WIZARD_PAGE_CHANGED = wx.adv.EVT_WIZARD_PAGE_CHANGED
wizmod.EVT_WIZARD_PAGE_CHANGING = wx.adv.EVT_WIZARD_PAGE_CHANGING
wizmod.EVT_WIZARD_CANCEL = wx.adv.EVT_WIZARD_CANCEL
wizmod.EVT_WIZARD_FINISHED = wx.adv.EVT_WIZARD_FINISHED
WizardPage = wx.adv.WizardPage

import os
import sys
import zipfile
import hashlib
import wx.lib.filebrowsebutton as filebrowse
import datetime
import builtins

import inspect

import Container
import Components
from AIAdapter import AdapterFactory
from AIPrompterDialog import AIPrompterDialog

_ = wx.GetTranslation

padding = 5
MAX_NB_PORT = 1000000
MIN_NB_PORT = 0
# Gives user's home directory
USERHOME = os.path.expanduser("~")


def _ses_generator_module():
	"""Return the enabled SES Generator plug-in module, or ``None``.

	When the plug-in is enabled, the AI Prompt button of the coupled model
	page opens its assistant instead of the generic AI dialog: the assistant
	builds the SES, then the structure that the wizard turns into a model.
	"""
	try:
		from PluginManager import PluginManager
	except Exception:
		return None

	if not PluginManager.is_enable("ses_generator"):
		return None

	module = sys.modules.get("ses_generator")

	if module is None:
		module = PluginManager.load_plugins("ses_generator")

	if module is None or not hasattr(module, "open_ses_assistant"):
		return None

	return module


def atomicCode(label):
	# Complete template for atomic model - header ends at line 71 (after closing """)
	# AI should insert new code AFTER the header (after line 71), not replace everything
	code = (
		"""# -*- coding: utf-8 -*-

\"\"\"
-------------------------------------------------------------------------------
 Name:          		{}.py
 Model description:     <description>
 Authors:       		{}
 Organization:  		<your organization>
 Current date & time:   {}
 License:       		GPL v3.0
-------------------------------------------------------------------------------
\"\"\"


### Specific import ------------------------------------------------------------
from DomainInterface import DomainBehavior
from DomainInterface.Object import Message

### Model class ----------------------------------------------------------------
class {}(DomainBehavior):"""
		.format(
			label,
			os.path.split(os.path.expanduser("~"))[-1],
			datetime.datetime.now(),  # noqa: DTZ005
			label,
		)
	)

	code += (
		f"""
	''' DEVS Class for the model {label}
	'''

	def __init__(self):
		''' Constructor.
		'''
		DomainBehavior.__init__(self)

		self.initPhase('IDLE',INFINITY)
	
	@transition("external")
	def extTransition(self, *args):
		''' DEVS external transition function.
		'''
		return self.getState()

	@handler("output")
	def outputFnc(self):
		''' DEVS output function.
		'''
		if len(self.OPorts) > 0:
			self.poke(self.OPorts[0], Message(1, self.timeNext))
		return {{}}

	@transition("internal")
	def intTransition(self):
		''' DEVS internal transition function.
		'''
		return self.getState()

	@handler("time_advance")
	def timeAdvance(self):
		''' DEVS Time Advance function.
		'''
		return self.getSigma()

	def finish(self, msg):
		''' Additional function which is lunched just before the end of the simulation.
		'''
		pass


### add confluent function only for PyPDEVS.
"""
	)

	code += (
		"""
	def confTransition(self, inputs):
		'''DEFAULT Confluent Transition Function.
		'''
		self.state = self.intTransition()
		self.state = self.extTransition(inputs)
		return self.getState()"""
		if "PyPDEVS" in DEFAULT_DEVS_DIRNAME  # type: ignore  # noqa: F821
		else ""
	)

	code += (
		"""

	def modelTransition(self, state):
		''' modelTransition method will be called at every step
			in simulated time on every model that transitioned
			in order to notify parent of structural change.
			Dynamic structure is possible for both Classic and Parallel DEVS,
			but only for local simulation.
		'''
		# Notify parent of structural change
		return True"""
		if "PyPDEVS" in DEFAULT_DEVS_DIRNAME  # type: ignore  # noqa: F821
		else ""
	)

	return code


def coupledCode(label):
	# Complete template for coupled model - header ends at line 175 (after closing """)
	# AI should insert new code AFTER the header (after line 175), not replace everything
	code = (
		"""# -*- coding: utf-8 -*-

\"\"\"
-------------------------------------------------------------------------------
 Name:      			{}.py
 Model description:     <description>
 Authors:   			{}
 Date:     				{}
-------------------------------------------------------------------------------
\"\"\"


from DomainInterface import DomainStructure

class {}(DomainStructure):"""
		.format(
			label,
			os.path.split(os.path.expanduser("~"))[-1],
			datetime.datetime.now(),  # noqa: DTZ005
			label,
		)
	)

	code += """

	def __init__(self):
		DomainStructure.__init__(self)

"""

	code += (
		"""
	### Dynamic structure only for PyPDEVS
	def modelTransition(self, state):
		''' modelTransition method will be called at every step
			in simulated time on every model that transitioned
			in order to notify parent of structural change.
			Dynamic structure is possible for both Classic and Parallel DEVS,
			but only for local simulation.
		'''
		### False if Top Level
		return True"""
		if "PyPDEVS" in DEFAULT_DEVS_DIRNAME  # type: ignore  # noqa: F821
		else ""
	)

	return code


## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# CLASSES DEFINITION
#
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##


class TextObjectValidator(wx.Validator):
	"""TextObjectValidator()"""

	def __init__(self):
		"""Constructor."""
		wx.Validator.__init__(self)

	def Clone(self):
		"""Clone method."""
		return TextObjectValidator()

	def Validate(self, win):
		"""Validate fields."""
		textCtrl = self.GetWindow()
		text = textCtrl.GetValue()

		if len(text.strip().split(" ")) > 1:
			wx.MessageBox(_("The field must contain a string without space!"), _("Info"))
			textCtrl.SetBackgroundColour("pink")
			textCtrl.SetFocus()
			textCtrl.Refresh()
			return False
		else:
			try:
				textCtrl.SetBackgroundColour(wx.SystemSettings_GetColour(wx.SYS_COLOUR_WINDOW))
			except AttributeError:
				textCtrl.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))
			finally:
				textCtrl.Refresh()
			return True

	def TransferToWindow(self):
		"""Prevent wxDialog from complaining."""
		return True

	def TransferFromWindow(self):
		"""Prevent wxDialog from complaining."""
		return True


class CustomPage(WizardPage):
	"""An extended panel obj with a few methods to keep track of its siblings.
	This should be modified and added to the wizard.  Season to taste."""

	def __init__(self, parent, title):
		"""Constructor."""
		WizardPage.__init__(self, parent)
		self.next = self.prev = None
		self.sizer = wx.BoxSizer(wx.VERTICAL)
		self.parent = parent
		self.title = wx.StaticText(self, wx.NewIdRef(), title)
		self.title.SetFont(
			wx.Font(18, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
		)
		self.sizer.Add(self.title, 0, wx.ALIGN_LEFT | wx.ALL, padding)
		self.sizer.Add(wx.StaticLine(self, wx.NewIdRef()), 0, wx.EXPAND | wx.ALL, padding)

		self.SetSizer(self.sizer)

	def add_stuff(self, stuff):
		"""Add aditional widgets to the bottom of the page"""
		self.sizer.Add(stuff, 0, wx.EXPAND | wx.ALL, padding)

	def SetNext(self, next):
		"""Set the next page"""
		self.next = next

	def SetPrev(self, prev):
		"""Set the previous page"""
		self.prev = prev

	def GetNext(self):
		"""Return the next page"""
		return self.next

	def GetPrev(self):
		"""Return the previous page"""
		return self.prev


class Wizard(wizmod):
	"""Add pages to this wizard object to make it useful."""

	def __init__(self, title, parent, img_filename=""):
		"""Constructor."""
		img = (
			wx.Bitmap(img_filename)
			if img_filename and os.path.exists(img_filename)
			else wx.NullBitmap
		)

		wizmod.__init__(self, parent, wx.NewIdRef(), title, img)

		self.SetPageSize((500, 400))

		# pages list
		self.pages = []

		# flag
		self.canceled_flag = False
		self.overwrite_flag = True

		# Lets catch the events
		self.Bind(wizmod.EVT_WIZARD_PAGE_CHANGED, self.on_page_changed)
		self.Bind(wizmod.EVT_WIZARD_PAGE_CHANGING, self.on_page_changing)
		self.Bind(wizmod.EVT_WIZARD_CANCEL, self.on_cancel)
		self.Bind(wizmod.EVT_WIZARD_FINISHED, self.on_finished)
		self.Bind(wx.EVT_CLOSE, self.on_close)

	def add_page(self, page):
		"""Add a wizard page to the list."""
		if self.pages:
			previous_page = self.pages[-1]
			page.SetPrev(previous_page)
			previous_page.SetNext(page)
		self.pages.append(page)

	def run(self):
		"""Run wizard and return boolean."""
		return self.RunWizard(self.pages[0])

	def on_page_changed(self, evt):
		"""Executed after the page has changed."""
		# if evt.GetDirection():  dir = "forward"
		# else:                   dir = "backward"
		# page = evt.GetPage()
		pass  # noqa: PIE790

	def on_page_changing(self, evt):
		"""Executed before the page changes, so we might veto it."""
		# if evt.GetDirection():  dir = "forward"
		# else:                   dir = "backward"
		# page = evt.GetPage()
		pass  # noqa: PIE790

	def on_cancel(self, evt):
		"""Cancel button has been pressed.  Clean up and exit without continuing."""
		self.canceled_flag = True
		wx.CallAfter(self.Destroy)

	def on_finished(self, evt):
		"""Finish button has been pressed.  Give the specified values"""
		pass  # noqa: PIE790

	def on_close(self, evt):
		"""Close button has been pressed. Destroy the wizard."""
		# wx.CallAfter(self.Destroy)
		self.canceled_flag = True
		evt.Skip()


class ModelGeneratorWizard(Wizard):
	"""Model Generator Wizard Class."""

	def __init__(self, *args, **kwargs):
		"""Constructor."""

		if "specific_domain_path" in kwargs:
			domain_path = (
				kwargs["specific_domain_path"] if kwargs["specific_domain_path"] else DOMAIN_PATH  # type: ignore  # noqa: F821
			)
			del kwargs["specific_domain_path"]
		else:
			domain_path = DOMAIN_PATH  # type: ignore  # noqa: F821

		Wizard.__init__(self, *args, **kwargs)

		# properties of model
		self.type = "Atomic"
		self.label = ""
		self.inputs = 1
		self.outputs = 1
		self.python_path = ""
		self.model_path = ""
		self.specific_behavior = ""
		self.detail = ""

		# special properties for Port
		self.id = None

		### Code generated by the IA (if selected by clicking on the button)
		self.generated_code = None
		### Experimental Frame metadata validated for the generated atomic model
		self.generated_experimental_frame_metadata = None

		### Structure generated by the IA for a coupled model
		self.generated_coupled_model = None
		self.coupled_structure = None
		### SES Generator plug-in: it replaces the generic AI coupled dialog
		self.ses_plugin = _ses_generator_module()
		self.ses_payload = None
		self.ses_generated = False
		### AI assistant session of the generated coupled model
		self.generated_coupled_session = None

		# canvas parent
		parent = self.GetParent()

		is_detached_framed = parent and isinstance(
			parent.GetTopLevelParent(), Container.DetachedFrame
		)

		# Create a page 1
		page1 = CustomPage(self, _("Type of DEVS Model"))
		bt1 = wx.RadioButton(page1, wx.NewIdRef(), _("Atomic model"), style=wx.RB_GROUP)
		bt2 = wx.RadioButton(page1, wx.NewIdRef(), _("Coupled model"))

		bt1.SetToolTipString = bt1.SetToolTip
		bt2.SetToolTipString = bt2.SetToolTip
		# btgpt.SetToolTipString = btgpt.SetToolTip

		bt1.SetToolTipString(
			_(
				"DEVS classic atomic model. It is used to define the behavior (or a part of behavior) of the system"
			)
		)
		bt2.SetToolTipString(
			_(
				"DEVS classic coupled model. It is used to define the structure (or a part of structure) of the system"
			)
		)
		# btgpt.SetToolTipString(_("DEVS classic atomic model made by GPT. It is used to define the behavior (or a part of behavior) of the system."))
		page1.add_stuff(wx.StaticText(page1, wx.NewIdRef(), _("Choose the DEVS model type:")))
		page1.add_stuff(bt1)
		page1.add_stuff(bt2)
		# page1.add_stuff(btgpt)

		### if left click on the DetachedFrame, port instance can be created
		if is_detached_framed:
			bt3 = wx.RadioButton(page1, wx.NewIdRef(), _("Input Port"))
			bt4 = wx.RadioButton(page1, wx.NewIdRef(), _("Output Port"))
			bt3.SetToolTipString = bt3.SetToolTip
			bt4.SetToolTipString = bt4.SetToolTip

			bt3.SetToolTipString(_("DEVS classic input model. It is used to link models"))
			bt4.SetToolTipString(_("DEVS classic output model. It is used to link models"))
			page1.add_stuff(bt3)
			page1.add_stuff(bt4)

			def onBt3Click(evt):
				"""input port radio button has been pressed. We redefine its action"""

				self.type = "IPort"
				page1.SetNext(page6)
				page6.SetNext(page5)
				page5.SetNext(None)
				page5.SetPrev(page1)
				page6.SetPrev(page1)

			def onBt4Click(evt):
				"""input port radio button has been pressed. We redefine its action"""

				self.type = "OPort"
				page1.SetNext(page7)
				page7.SetNext(page5)
				page5.SetNext(None)
				page5.SetPrev(page1)
				page7.SetPrev(page1)

			bt3.Bind(wx.EVT_RADIOBUTTON, onBt3Click)
			bt4.Bind(wx.EVT_RADIOBUTTON, onBt4Click)

		def python_path_call_back(evt):
			fn = evt.GetEventObject().GetValue()
			cls = Components.GetClass(fn)

			if inspect.isclass(cls):
				### import are here because the simulator (PyDEVS or PyPDEVS) require it
				from DomainInterface import DomainBehavior
				from DomainInterface import DomainStructure

				if not (issubclass(cls, DomainBehavior) or issubclass(cls, DomainStructure)):
					dlg = wx.MessageDialog(
						parent,
						_(
							"The python file must contain a class that inherit of DomainBehavior or DomainStructure master class.\n Please choose a correct python file."
						),
						_("Wizard Manager"),
						wx.ID_OK | wx.ICON_ERROR,
					)
					dlg.ShowModal()
			else:
				dlg = wx.MessageDialog(
					parent,
					_(
						"The python file not includes a class definition.\n Please choose a correct python file."
					),
					_("Wizard Manager"),
					wx.ID_OK | wx.ICON_ERROR,
				)
				dlg.ShowModal()

		def plugin_path_call_back(evt):
			fn = evt.GetEventObject().GetValue()
			if os.path.basename(fn) != "plugins.py":
				dlg = wx.MessageDialog(
					parent,
					_(
						"The name of plugin python file must be plugins.py.\n Please choose a correct plugin python file."
					),
					_("Wizard Manager"),
					wx.ID_OK | wx.ICON_ERROR,
				)
				dlg.ShowModal()

		# Create a page 2
		page2 = CustomPage(self, _("Atomic Model (AMD)"))

		bt5 = wx.CheckBox(page2, wx.NewIdRef(), _("Default python file"))
		bt5.SetValue(True)
		bt5.SetToolTipString = bt5.SetToolTip
		bt5.SetToolTipString(_("Choose python file from specific directory"))
		bt51 = wx.CheckBox(page2, wx.NewIdRef(), _("No plugin file"))
		bt51.SetToolTipString = bt51.SetToolTip
		bt51.SetToolTipString(_("Choose plugin file from specific directory"))
		bt51.SetValue(True)
		cb0 = wx.ComboBox(
			page2,
			wx.NewIdRef(),
			_("Default"),
			choices=[_("Default"), _("Generator"), _("Viewer"), _("Collector")],
			style=wx.CB_READONLY,
		)

		# AI button
		bt_ai = wx.Button(page2, wx.NewIdRef(), _("AI Prompt"))
		bt_ai.SetToolTipString = bt_ai.SetToolTip
		bt_ai.SetToolTipString(
			_("Allow to generate the Python code from a Generative AI using a prompt")
		)
		bt_ai.Disable()

		# filebrowse properties
		fb1 = filebrowse.FileBrowseButton(
			page2,
			wx.NewIdRef(),
			startDirectory=DOMAIN_PATH,  # type: ignore  # noqa: F821
			labelText="",
			fileMask="Python File (*.py)|*.py|Compliled Python File (*.pyc)|*.pyc",
			toolTip=bt5.GetToolTip().GetTip(),
			changeCallback=python_path_call_back,
		)
		fb12 = filebrowse.FileBrowseButton(
			page2,
			wx.NewIdRef(),
			startDirectory=DOMAIN_PATH,  # type: ignore  # noqa: F821
			labelText="",
			fileMask="plugins.py",
			toolTip=bt51.GetToolTip().GetTip(),
			changeCallback=plugin_path_call_back,
		)
		fb1.Enable(False)
		fb12.Enable(False)

		# Create a vertical box sizer for bt5, fb1, and btn_ai
		file_sizer = wx.BoxSizer(wx.VERTICAL)
		file_sizer.Add(fb1, 0, wx.EXPAND)
		file_sizer.Add(bt_ai, 0, wx.EXPAND)

		vbox2 = wx.FlexGridSizer(7, 2, 3, 3)

		# Make both columns growable, so each item will resize equally in width
		vbox2.AddGrowableCol(0)
		vbox2.AddGrowableCol(1)

		vbox2.AddMany(
			[
				(
					wx.StaticText(page2, wx.NewIdRef(), _("Label")),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.TextCtrl(
						page2,
						wx.NewIdRef(),
						value=_("Atomic_Name"),
						validator=TextObjectValidator(),
					),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.StaticText(page2, wx.NewIdRef(), _("Specific Behavior")),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(cb0, 0, wx.EXPAND),
				(
					wx.StaticText(page2, wx.NewIdRef(), _("Inputs")),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.SpinCtrl(page2, wx.NewIdRef(), "1", min=MIN_NB_PORT, max=MAX_NB_PORT),
					0,
					wx.EXPAND,
				),
				(
					wx.StaticText(page2, wx.NewIdRef(), _("Outputs")),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.SpinCtrl(page2, wx.NewIdRef(), "1", min=MIN_NB_PORT, max=MAX_NB_PORT),
					0,
					wx.EXPAND,
				),
				(bt5, 0),
				(file_sizer, 0, wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL),
				(bt51, 0),
				(fb12, 0, wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL),
			]
		)

		vb1 = wx.BoxSizer(wx.VERTICAL)
		vb1.Add(vbox2, 0, wx.EXPAND)

		sb1 = wx.StaticBoxSizer(
			wx.StaticBox(page2, wx.NewIdRef(), _("Properties")), orient=wx.VERTICAL
		)
		sb1.Add(vb1, 0, wx.EXPAND)

		page2.add_stuff(sb1)

		# Create a page 3
		page3 = CustomPage(self, _("Coupled Model (CMD)"))
		sb2 = wx.StaticBoxSizer(
			wx.StaticBox(page3, wx.NewIdRef(), _("Properties")), orient=wx.VERTICAL
		)
		vb2 = wx.BoxSizer(wx.VERTICAL)

		vbox3 = wx.FlexGridSizer(6, 2, 3, 3)

		# Make both columns growable, so each item will resize equally in width
		vbox3.AddGrowableCol(0)
		vbox3.AddGrowableCol(1)

		bt6 = wx.CheckBox(page3, wx.NewIdRef(), _("Default python file"))
		bt6.SetToolTipString = bt6.SetToolTip
		bt6.SetToolTipString(bt5.GetToolTip().GetTip())
		bt6.SetValue(True)

		bt61 = wx.CheckBox(page3, wx.NewIdRef(), _("No plugin file"))
		bt61.SetToolTipString = bt61.SetToolTip
		bt61.SetToolTipString(bt51.GetToolTip().GetTip())
		bt61.SetValue(True)

		# filebrowse properties
		fb4 = filebrowse.FileBrowseButton(
			page3,
			wx.NewIdRef(),
			startDirectory=DOMAIN_PATH,  # type: ignore  # noqa: F821
			labelText="",
			fileMask="Python File (*.py)|*.py|Compliled Python File (*.pyc)|*.pyc",
			toolTip=bt6.GetToolTip().GetTip(),
			changeCallback=plugin_path_call_back,
		)
		fb41 = filebrowse.FileBrowseButton(
			page3,
			wx.NewIdRef(),
			startDirectory=DOMAIN_PATH,  # type: ignore  # noqa: F821
			labelText="",
			fileMask="plugins.py",
			toolTip=bt61.GetToolTip().GetTip(),
			changeCallback=plugin_path_call_back,
		)

		# AI button
		bt_ai_coupled = wx.Button(page3, wx.NewIdRef(), _("AI Prompt"))
		bt_ai_coupled.SetToolTipString = bt_ai_coupled.SetToolTip
		bt_ai_coupled.SetToolTipString(
			_(
				"Generate the coupled model structure (submodels and couplings) "
				"from a Generative AI using a prompt"
			)
		)
		bt_ai_coupled.Disable()

		fb4.Enable(False)
		fb41.Enable(False)

		# Create a vertical box sizer for fb4 and the AI button
		file_sizer3 = wx.BoxSizer(wx.VERTICAL)
		file_sizer3.Add(fb4, 0, wx.EXPAND)
		file_sizer3.Add(bt_ai_coupled, 0, wx.EXPAND)
		vbox3.AddMany(
			[
				(
					wx.StaticText(page3, wx.NewIdRef(), _("Label")),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.TextCtrl(
						page3,
						wx.NewIdRef(),
						value=_("Coupled_Name"),
						validator=TextObjectValidator(),
					),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.StaticText(page3, wx.NewIdRef(), _("Inputs")),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.SpinCtrl(page3, wx.NewIdRef(), "1", min=MIN_NB_PORT, max=MAX_NB_PORT),
					0,
					wx.EXPAND,
				),
				(
					wx.StaticText(page3, wx.NewIdRef(), _("Outputs")),
					0,
					wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
				),
				(
					wx.SpinCtrl(page3, wx.NewIdRef(), "1", min=MIN_NB_PORT, max=MAX_NB_PORT),
					0,
					wx.EXPAND,
				),
				(bt6, 0),
				(file_sizer3, 0, wx.EXPAND),
				(bt61, 0),
				(fb41, 0, wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL),
			]
		)

		vb2.Add(vbox3, 0, wx.EXPAND)
		sb2.Add(vb2, 0, wx.EXPAND)
		page3.add_stuff(sb2)

		# Create a page 4_1
		page4_1 = CustomPage(self, _("Finish"))
		# save filebrowse
		filename = vbox2.GetItem(1).GetWindow().GetValue()
		init = os.path.join(domain_path, f"{filename}.amd")
		fb2 = filebrowse.FileBrowseButton(
			page4_1,
			wx.NewIdRef(),
			initialValue=init,
			fileMode=wx.FD_SAVE,
			# startDirectory = DOMAIN_PATH,
			labelText=_("Save as"),
			fileMask="*.amd",
		)

		page4_1.add_stuff(fb2)

		# Create a page 4_2
		page4_2 = CustomPage(self, _("Finish"))
		init = os.path.join(domain_path, f"{vbox3.GetItem(1).GetWindow().GetValue()}.cmd")
		# save filebrowse
		fb3 = filebrowse.FileBrowseButton(
			page4_2,
			wx.NewIdRef(),
			initialValue=init,
			fileMode=wx.FD_SAVE,
			# startDirectory = DOMAIN_PATH,
			labelText=_("Save as"),
			fileMask="*.cmd",
		)
		page4_2.add_stuff(fb3)

		# Create a page 4_3 - chat gpt
		# page4_3 = CustomPage(self, _('Finish'))
		# init =  os.path.join(domain_path, "%s.amd"%flex_grid_sizer.GetItem(1).GetWindow().GetValue())
		# # save filebrowse
		# fb_gpt = filebrowse.FileBrowseButton(	page4_3,
		# 									wx.NewIdRef(),
		# 									initialValue = init,
		# 									fileMode=wx.FD_SAVE,
		# 									#startDirectory = DOMAIN_PATH,
		# 									labelText = _("Save as"),
		# 									fileMask = '*.amd')
		# page4_3.add_stuff(fb_gpt)

		# Create a page 5
		page5 = CustomPage(self, _("Finish"))
		page5.add_stuff(wx.StaticText(page5, wx.NewIdRef(), _("Port model has been created.")))

		### if left click on the DetachedFrame, port instance can be created
		if is_detached_framed:
			# Create a page 6
			page6 = CustomPage(self, _("Input Port"))
			sb3 = wx.StaticBoxSizer(
				wx.StaticBox(page6, wx.NewIdRef(), _("Properties")), orient=wx.VERTICAL
			)
			vb3 = wx.BoxSizer(wx.VERTICAL)
			# page6.add_stuff(wx.StaticBox(page6, -1, _('Properties')))
			cb_id1 = wx.CheckBox(page6, wx.NewIdRef(), _("Automatic Id"))
			spin_id1 = wx.SpinCtrl(
				page6,
				wx.NewIdRef(),
				str(parent.diagram.GetiPortCount()),
				min=MIN_NB_PORT,
				max=MAX_NB_PORT,
			)
			cb_id1.SetValue(True)
			spin_id1.Enable(False)
			vbox6 = wx.GridSizer(2, 2, 3, 3)
			vbox6.AddMany(
				[
					(
						wx.StaticText(page6, wx.NewIdRef(), _("Label")),
						0,
						wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
					),
					(
						wx.TextCtrl(page6, wx.NewIdRef(), value=_("IPort ")),
						0,
						wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
					),
					(cb_id1, 0),
					(spin_id1, 0, wx.EXPAND),
				]
			)
			vb3.Add(vbox6, 0, wx.EXPAND)
			sb3.Add(vb3, 0, wx.EXPAND)

			page6.add_stuff(sb3)
			# page6.add_stuff(vbox6)

			# Create a page 7
			page7 = CustomPage(self, _("Output Port"))
			# page7.add_stuff(wx.StaticBox(page7, -1, _('Properties')))
			sb4 = wx.StaticBoxSizer(
				wx.StaticBox(page7, wx.NewIdRef(), _("Properties")), orient=wx.VERTICAL
			)
			vb4 = wx.BoxSizer(wx.VERTICAL)
			cb_id2 = wx.CheckBox(page7, wx.NewIdRef(), _("Automatic Id"))
			spin_id2 = wx.SpinCtrl(
				page7,
				wx.NewIdRef(),
				str(parent.diagram.GetoPortCount()),
				min=MIN_NB_PORT,
				max=MAX_NB_PORT,
			)
			cb_id2.SetValue(True)
			spin_id2.Enable(False)
			vbox7 = wx.GridSizer(2, 2, 3, 3)
			vbox7.AddMany(
				[
					(
						wx.StaticText(page7, wx.NewIdRef(), _("Label")),
						0,
						wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
					),
					(
						wx.TextCtrl(page7, wx.NewIdRef(), value=_("OPort ")),
						0,
						wx.EXPAND | wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL,
					),
					(cb_id2, 0),
					(spin_id2, 0, wx.EXPAND),
				]
			)
			vb4.Add(vbox7, 0, wx.EXPAND)
			sb4.Add(vb4, 0, wx.EXPAND)

			page7.add_stuff(sb4)

		def onBt1Click(evt):
			"""Atomic radio button has been pressed.
			We redefine its action.
			"""

			self.type = "Atomic"
			page1.SetNext(page2)
			page2.SetPrev(page1)
			page2.SetNext(page4_1)
			page4_1.SetPrev(page2)

		def onBt2Click(evt):
			"""Coupled radio button has been pressed.
			We redefine its action.
			"""

			self.type = "Coupled"
			page1.SetNext(page3)
			page3.SetPrev(page1)
			### the last page asks for the archive of the coupled model
			page3.SetNext(page4_2)
			page4_2.SetPrev(page3)
			### the SES Generator plug-in provides the coupled model assistant
			self.ses_plugin = _ses_generator_module()
			bt_ai_coupled.Enable(self.ses_plugin is not None)

		# def onBtAIClick(evt):
		# 	""" Atomic radio button has been pressed.
		# 		We redefine its action.
		# 	"""

		# 	self.type = "AtomicAI"
		# 	page1.SetNext(page_gpt)
		# 	page2.SetPrev(page1)
		# 	page2.SetNext(page4_3)
		# 	page4_1.SetPrev(page_gpt)

		def onBtAIPromtDiag(evt):
			"""

			Args:
				evt (_type_): _description_
			"""
			# Check the selected AI (in preferences AI panel)
			selected_ia = getattr(builtins, "SELECTED_IA", "")

			if selected_ia:
				### load the AI params
				param = PARAMS_IA  # type: ignore  # noqa: F821

				adapter = AdapterFactory.get_adapter_instance(parent=None, params=param)

				# Dialog to play with the AI chat
				dialog = AIPrompterDialog(None, _("AI Code Generator"), "", adapter)

				# Show the dialog modally and retrieve the result
				result = dialog.ShowModal()
				if result == wx.ID_OK:
					# Access the user input after the dialog has closed
					self.generated_code = dialog.generated_code
					metadata = getattr(dialog, "experimental_frame_metadata", None)
					self.generated_experimental_frame_metadata = (
						dict(metadata) if isinstance(metadata, dict) else None
					)

				dialog.Destroy()
			else:
				dlg = wx.MessageDialog(
					parent,
					_("Generative AI must be selected in the Preferences."),
					_("Wizard Manager"),
					wx.ID_OK | wx.ICON_INFORMATION,
				)
				dlg.ShowModal()

		def generate_coupled_with_ses(plugin, model_name, inputs, outputs):
			"""Generate the coupled structure with the SES Generator plug-in.

			The plug-in only provides the SES and the structure: the archive
			is written by the wizard, at the path chosen in its last page.
			"""
			### the assistant works on a block that is not yet in the diagram
			canvas = self.GetParent()

			if not isinstance(canvas, Container.ShapeCanvas):
				canvas = None

			block = plugin.create_pending_block(canvas, model_name)
			block.input = int(inputs)
			block.output = int(outputs)

			result = plugin.open_ses_assistant(
				block,
				parent=self,
				canvas=canvas,
				create=False,
				structure_only=True,
			)

			if not result or not result.get("structure"):
				return

			structure = result["structure"]
			self.generated_coupled_model = structure
			self.coupled_structure = structure
			self.ses_payload = result.get("payload")
			self.ses_generated = True

			### the last page asks for the archive of the coupled model
			page3.SetNext(page4_2)

		def onBtAIPromtDiagCoupled(evt):
			"""Open the AI assistant to generate a coupled model structure."""
			### parameters of the coupled model from the wizard page
			model_name = vbox3.GetItem(1).GetWindow().GetValue()
			inputs = vbox3.GetItem(3).GetWindow().GetValue()
			outputs = vbox3.GetItem(5).GetWindow().GetValue()

			### the SES Generator plug-in takes precedence when it is enabled
			plugin = _ses_generator_module()
			self.ses_plugin = plugin

			if plugin is not None:
				generate_coupled_with_ses(plugin, model_name, inputs, outputs)
				return

			selected_ia = getattr(builtins, "SELECTED_IA", "")

			if not selected_ia:
				dlg = wx.MessageDialog(
					parent,
					_("Generative AI must be selected in the Preferences."),
					_("Wizard Manager"),
					wx.ID_OK | wx.ICON_INFORMATION,
				)
				dlg.ShowModal()
				return

			### models available to compose the coupled model
			try:
				from CoupledStructure import build_model_catalog

				catalog = build_model_catalog()
			except Exception as error:
				catalog = []
				sys.stderr.write(_(f"Unable to build the model catalog: {error}\n"))  # noqa: INT001

			### load the AI params
			adapter = AdapterFactory.get_adapter_instance(
				parent=None,
				params=PARAMS_IA,  # type: ignore  # noqa: F821
			)

			dialog = AIPrompterDialog(
				None,
				_("AI Coupled Model Generator"),
				"",
				adapter,
				model_kind="coupled",
				model_name=model_name,
				inputs=inputs,
				outputs=outputs,
				catalog=catalog,
			)

			result = dialog.ShowModal()
			if result == wx.ID_OK and dialog.coupled_model:
				self.generated_coupled_model = dialog.coupled_model
				### this model does not carry an SES
				self.ses_payload = None
				self.ses_generated = False
				### keep the conversation so it is stored in the .cmd file
				self.generated_coupled_session = dialog.session_payload()

			dialog.Destroy()

		# event handler for check button
		def onBt5Check(evt):
			"""Python file selector is checked."""
			# Check the selected AI (in preferences AI panel)
			selected_ia = getattr(builtins, "SELECTED_IA", "")

			fb1.Enable(not evt.GetEventObject().GetValue())
			bt_ai.Enable(not evt.GetEventObject().GetValue() and selected_ia != "")

		# event handler for check button
		def onBt51Check(evt):
			"""Python file selector is checked."""
			fb12.Enable(not evt.GetEventObject().GetValue())

		def onBt6Check(evt):
			"""Python file selector is checked."""
			fb4.Enable(not evt.GetEventObject().GetValue())
			bt_ai_coupled.Enable(self.ses_plugin is not None)

		# event handler for check button
		def onBt61Check(evt):
			"""Python file selector is checked."""
			fb41.Enable(not evt.GetEventObject().GetValue())

		def onCbId1(evt):
			"""CbId1"""
			spin_id1.Enable(not evt.GetEventObject().GetValue())

		def onCbId2(evt):
			"""CbId2"""
			spin_id2.Enable(not evt.GetEventObject().GetValue())

		def OnSpecificBehavior(evt):
			"""Active ou désactive les champs de contrôle en fonction du comportement spécifique pour la page 2 et GPT"""

			### Récupération de la valeur du comportement spécifique sélectionné
			val = evt.GetEventObject().GetValue()

			### si 'Generator', 0 input et x output (1 par défaut)
			if val == _("Generator"):
				# Aucun input
				vbox2.GetItem(5).GetWindow().SetValue(0)
				if vbox2.GetItem(7).GetWindow().GetValue() == 0:
					vbox2.GetItem(7).GetWindow().SetValue(1)

				# Désactiver le choix des inputs
				vbox2.GetItem(4).GetWindow().Enable(False)
				vbox2.GetItem(5).GetWindow().Enable(False)
				# Activer le choix des outputs
				vbox2.GetItem(6).GetWindow().Enable(True)
				vbox2.GetItem(7).GetWindow().Enable(True)

			### si 'Collector' ou 'Viewer', 0 output et x input (1 par défaut)
			elif val in (_("Collector"), _("Viewer")):
				# Aucun output
				vbox2.GetItem(7).GetWindow().SetValue(0)
				if vbox2.GetItem(5).GetWindow().GetValue() == 0:
					vbox2.GetItem(5).GetWindow().SetValue(1)

				# Désactiver le choix des outputs
				vbox2.GetItem(7).GetWindow().Enable(False)
				vbox2.GetItem(6).GetWindow().Enable(False)
				# Activer le choix des inputs
				vbox2.GetItem(5).GetWindow().Enable(True)
				vbox2.GetItem(4).GetWindow().Enable(True)

			### si 'Default', 1 output et 1 input
			else:
				# Activer tous les choix (inputs et outputs)
				vbox2.GetItem(5).GetWindow().Enable(True)
				vbox2.GetItem(4).GetWindow().Enable(True)
				vbox2.GetItem(6).GetWindow().Enable(True)
				vbox2.GetItem(7).GetWindow().Enable(True)
				vbox2.GetItem(5).GetWindow().SetValue(1)
				vbox2.GetItem(7).GetWindow().SetValue(1)

		def OnInputAMDLabel(evt):
			fb2.SetValue(os.path.join(domain_path, f"{evt.GetString()}.amd"))

		# def OnInputAMDLabelGPT(evt):
		# 	fb_gpt.SetValue(os.path.join(domain_path, "%s.amd"%evt.GetString()))

		def OnInputCMDLabel(evt):
			fb3.SetValue(os.path.join(domain_path, f"{evt.GetString()}.cmd"))

		# Binding
		bt1.Bind(wx.EVT_RADIOBUTTON, onBt1Click)
		bt2.Bind(wx.EVT_RADIOBUTTON, onBt2Click)
		# btgpt.Bind(wx.EVT_RADIOBUTTON, onBtAIClick)
		bt5.Bind(wx.EVT_CHECKBOX, onBt5Check)
		bt_ai.Bind(wx.EVT_BUTTON, onBtAIPromtDiag)
		bt51.Bind(wx.EVT_CHECKBOX, onBt51Check)
		bt6.Bind(wx.EVT_CHECKBOX, onBt6Check)
		bt_ai_coupled.Bind(wx.EVT_BUTTON, onBtAIPromtDiagCoupled)
		bt61.Bind(wx.EVT_CHECKBOX, onBt61Check)
		### if left click on the DetachedFrame, port instance can be created
		if is_detached_framed:
			cb_id1.Bind(wx.EVT_CHECKBOX, onCbId1)
			cb_id2.Bind(wx.EVT_CHECKBOX, onCbId2)
		cb0.Bind(wx.EVT_COMBOBOX, OnSpecificBehavior)
		# combobox_specific_behavior.Bind(wx.EVT_COMBOBOX, OnSpecificBehavior)
		amd_input_label = vbox2.GetItem(1).GetWindow()
		amd_input_label.Bind(wx.EVT_TEXT, OnInputAMDLabel)
		# amd_input_label_gpt = flex_grid_sizer.GetItem(1).GetWindow()
		# amd_input_label_gpt.Bind(wx.EVT_TEXT, OnInputAMDLabelGPT)
		cmd_input_label = vbox3.GetItem(1).GetWindow()
		cmd_input_label.Bind(wx.EVT_TEXT, OnInputCMDLabel)

		# Add some more pages
		self.add_page(page1)
		self.add_page(page2)
		self.add_page(page3)
		self.add_page(page4_1)
		self.add_page(page4_2)
		self.add_page(page5)
		# self.add_page(page_gpt)
		# self.add_page(page4_3)

		### if left click on the DetachedFrame, port instance can be created
		if is_detached_framed:
			self.add_page(page6)
			self.add_page(page7)

		# define next and prev
		page1.SetNext(page2)
		page2.SetNext(page4_1)
		page2.SetPrev(page1)
		page3.SetPrev(page1)
		page3.SetNext(page4_2)
		page4_1.SetPrev(page2)
		page4_2.SetPrev(page3)
		page4_1.SetNext(None)
		page4_2.SetNext(None)

	def apply_coupled_structure(self, block):
		"""Apply the AI-generated coupled structure to ``block``.

		No-op when no structure was generated. Returns a
		``(submodel_count, connection_count)`` tuple, or ``None`` on error.
		"""
		structure = self.coupled_structure

		if not structure:
			return 0, 0

		from CoupledStructure import CoupledStructureError, apply_coupled_structure

		ses_plugin = self.ses_plugin or _ses_generator_module()
		copy_existing = False

		if ses_plugin is not None and hasattr(ses_plugin, "plugin_config"):
			copy_existing = bool(ses_plugin.plugin_config().get("copy_existing"))

		try:
			result = apply_coupled_structure(
				block,
				structure,
				copy_existing=copy_existing,
			)
		except CoupledStructureError as error:
			message = _("The coupled model structure could not be applied:\n%s") % error
			sys.stderr.write(message + "\n")
			wx.MessageBox(message, _("Coupled model"), wx.OK | wx.ICON_ERROR)
			return None
		except Exception as error:
			message = _("Unexpected error while building the coupled model:\n%s") % error
			sys.stderr.write(message + "\n")
			wx.MessageBox(message, _("Coupled model"), wx.OK | wx.ICON_ERROR)
			return None

		### keep the SES on the block: the save hook embeds it in the archive
		if self.ses_payload:
			plugin = self.ses_plugin or _ses_generator_module()

			if plugin is not None and hasattr(plugin, "attach_ses_payload"):
				plugin.attach_ses_payload(block, self.ses_payload)

		return result

	def on_finished(self, evt):
		"""Finish button has been pressed.
		Give the specified values.
		"""

		# gridsizer depending on the type of choosing model
		if self.type in ("IPort", "OPort"):
			page = self.pages[8] if self.type == "IPort" else self.pages[9]
			gridSizer = page.sizer.GetItem(2).GetSizer().GetItem(0).GetSizer().GetItem(0).GetSizer()
			textCtrl = gridSizer.GetItem(1).GetWindow()
			self.label = textCtrl.GetValue()
			self.id = gridSizer.GetItem(3).GetWindow().GetValue()
			self.python_path = os.path.join(DOMAIN_PATH, "Basic", self.type + ".py")  # type: ignore  # noqa: F821

		else:
			if self.type == "Atomic":
				gridSizer = (
					self.pages[1]
					.sizer.GetItem(2)
					.GetSizer()
					.GetItem(0)
					.GetSizer()
					.GetItem(0)
					.GetSizer()
				)
				file_sizer = gridSizer.GetItem(9).GetSizer()
				# Vérifiez si file_sizer est bien un BoxSizer
				if isinstance(file_sizer, wx.BoxSizer):
					filebrowse_python = file_sizer.GetItem(0).GetWindow()
				else:
					filebrowse_python = gridSizer.GetItem(9).GetWindow()

				filebrowse_plugin = gridSizer.GetItem(11).GetWindow()
				filebrowse_model = self.pages[3].sizer.GetItem(2).GetWindow()

				### test if extention exists
				model_path = filebrowse_model.GetValue()
				if not model_path.endswith(".amd"):
					model_path += ".amd"

				# give the label
				textCtrl = gridSizer.GetItem(1).GetWindow()
				### give the python filename, inputs and outputs of corresponding model
				in_SpinCtrl = gridSizer.GetItem(5).GetWindow()
				out_SpinCtrl = gridSizer.GetItem(7).GetWindow()
				### give the specific behavior which can be Default, Generator or Collector (Scope and Disk)
				specific_behavior = gridSizer.GetItem(3).GetWindow()
				self.specific_behavior = specific_behavior.GetValue()

			elif self.type == "Coupled":
				gridSizer = (
					self.pages[2]
					.sizer.GetItem(2)
					.GetSizer()
					.GetItem(0)
					.GetSizer()
					.GetItem(0)
					.GetSizer()
				)
				file_sizer = gridSizer.GetItem(7).GetSizer()
				# the python file browser is wrapped with the AI button
				if isinstance(file_sizer, wx.BoxSizer):
					filebrowse_python = file_sizer.GetItem(0).GetWindow()
				else:
					filebrowse_python = gridSizer.GetItem(7).GetWindow()

				filebrowse_plugin = gridSizer.GetItem(9).GetWindow()
				filebrowse_model = self.pages[4].sizer.GetItem(2).GetWindow()

				### test if extention exists
				model_path = filebrowse_model.GetValue()
				if not model_path.endswith(".cmd"):
					model_path += ".cmd"

				# give the label
				textCtrl = gridSizer.GetItem(1).GetWindow()
				### give the python filename, inputs and outputs of corresponding model
				in_SpinCtrl = gridSizer.GetItem(3).GetWindow()
				out_SpinCtrl = gridSizer.GetItem(5).GetWindow()

			self.model_path = os.path.abspath(model_path)
			self.python_path = filebrowse_python.GetValue()
			self.plugin_path = filebrowse_plugin.GetValue()

			self.label = textCtrl.GetValue()
			self.id = 0
			self.inputs = in_SpinCtrl.GetValue()
			self.outputs = out_SpinCtrl.GetValue()

			### a structure generated by the AI drives the model ports and content
			if self.type == "Coupled" and self.generated_coupled_model:
				structure = self.generated_coupled_model
				self.inputs = int(structure.get("inputs", self.inputs))
				self.outputs = int(structure.get("outputs", self.outputs))
				self.coupled_structure = structure

			# print("the path : %s\nthe name: %s\nThe inputs ports:%s\n the ouputports:%s\n"%(self.model_path, self.label, self.inputs, self.outputs))

			### model path exist ?
			if os.path.exists(self.model_path):
				msg = _("%s already exist.\nDo you want to rewrite it ?") % (self.model_path)
				dlg = wx.MessageDialog(
					self, msg, _("Wizard Manager"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION
				)
				if dlg.ShowModal() in (wx.ID_NO, wx.ID_CANCEL):
					self.overwrite_flag = False

			if self.overwrite_flag:
				### create the model on the disk
				try:
					zout = zipfile.ZipFile(self.model_path, "w")
				except Exception as info:
					sys.stdout.write(_(f"ERROR: Enable to create Zip file in Wizard GUI ({info})"))  # noqa: INT001
					return False
				else:
					generated_source = None
					if self.python_path == "":
						### generate the class code as string
						if self.type == "Atomic":
							if self.generated_code:
								string = self.generated_code
							else:
								string = atomicCode(self.label)
						else:
							string = coupledCode(self.label)

						### python filename as the same name as the model_path
						py_name = os.path.basename(self.model_path).split(".")[0]
						py_fn = f"{py_name}.py"

						### if the user change the filename before the end
						if self.label != py_name:
							string = string.replace(self.label, py_name)

						### check that the generated code is valid python before writing it
						### into the archive. Otherwise the model cannot be imported and
						### the archive would keep the placeholder DEVSimPyModel.dat.
						try:
							compile(string, py_fn, "exec")
						except SyntaxError as error:
							zout.close()
							if os.path.exists(self.model_path):
								os.remove(self.model_path)
							dlg = wx.MessageDialog(
								self,
								_("Error in the generated python code %s:\n%s") % (py_fn, error),
								_("Wizard Manager"),
								wx.OK | wx.ICON_ERROR,
							)
							dlg.ShowModal()
							return False

						generated_source = string
						### write class code into the python filename
						zout.writestr(py_fn, string)

						### update the python path
						self.python_path = os.path.join(self.model_path, py_fn)
					else:
						py_file = os.path.basename(self.python_path)
						zout.write(self.python_path, py_file)

						self.python_path = os.path.join(self.model_path, py_file)

						### force model file (.amd or cmd) to have same name with the python file
						# ext = os.path.basename(self.model_path).split('.')[1]
						# self.model_path = os.path.join(os.path.dirname(self.model_path), "%s.%s"%(py_file.split('.')[0],ext))

					zout.writestr("DEVSimPyModel.dat", _("Call SaveFile method first!"))

					if self.plugin_path != "":
						zout.write(
							self.plugin_path,
							os.path.join("plugins", os.path.basename(self.plugin_path)),
						)

					zout.close()

					### keep the validated Experimental Frame inside the new atomic model
					if (
						self.type == "Atomic"
						and generated_source is not None
						and self.generated_experimental_frame_metadata
						and self.model_path.lower().endswith(".amd")
					):
						self._store_generated_experimental_frame_metadata(
							generated_source
						)

					### keep the AI assistant session inside the new coupled model
					if (
						self.type == "Coupled"
						and self.generated_coupled_session
						and self.model_path.lower().endswith((".cmd", ".amd"))
					):
						import AICoupledSession

						AICoupledSession.save_session(
							self.model_path,
							self.generated_coupled_session,
							session_id=self.generated_coupled_session.get("session_id"),
						)
			else:
				### search python file in archive
				zin = zipfile.ZipFile(self.model_path, "r")
				info_list = zin.infolist()
				### si le nom du fichier python py est le meme que le self.makeConnectionShape(sn, tn) nom du modèle .amd ou .cmd
				name = f"{os.path.splitext(os.path.basename(self.model_path))[0]}.py"
				if name in info_list:
					self.python_path = os.path.join(self.model_path, name)
				### sinon on cherche le .py dans le modèle en excluant plugins.py
				else:
					for item in info_list:
						name, ext = os.path.splitext(item.filename)
						if ext == ".py" and name != "plugins":
							self.python_path = os.path.join(self.model_path, item.filename)
							### TODO: get class from python file and test with insepct module if is submodule of DomainBehavior
							break
				zin.close()

		return True

	def _store_generated_experimental_frame_metadata(self, source):
		"""Store the validated Experimental Frame in the generated ``.amd``."""
		metadata = self.generated_experimental_frame_metadata

		if (
			not isinstance(metadata, dict)
			or not self.model_path.lower().endswith(".amd")
		):
			return False

		import AtomicModelValidator as validator

		components = metadata.get("ef_components")

		if not validator.experimental_frame_components_valid(components):
			return False

		payload = dict(metadata)
		payload["version"] = validator.EF_METADATA_VERSION
		payload["ef_components"] = dict(components)
		payload["source_sha256"] = hashlib.sha256(
			str(source or "").encode("utf-8")
		).hexdigest()
		payload["model_class"] = validator.model_class_from_source(
			source,
			fallback=os.path.splitext(os.path.basename(self.model_path))[0],
		)
		payload["model_label"] = self.label or payload.get("model_label", "")

		return validator.write_experimental_frame_metadata(self.model_path, payload)
