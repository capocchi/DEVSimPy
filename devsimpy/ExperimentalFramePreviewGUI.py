# -*- coding: utf-8 -*- # noqa: UP009

"""
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# ExperimentalFramePreviewGUI.py ---
#                           --------------------------------
#                       Copyright (c) 2026
#                L. CAPOCCHI (capocchi@univ-corse.fr)
#            SPE Lab - SISU Group - University of Corsica
#                       --------------------------------
# Version 1.0
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# GENERAL NOTES AND REMARKS:
# Modeless window displaying the Experimental Frame stored in the .amd archive
# of an atomic library model.
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
"""

import os

import wx

_ = wx.GetTranslation


def experimental_frame_component_names():
	"""Return the canonical Experimental Frame component names."""
	try:
		import AtomicModelValidator as validator

		return tuple(getattr(validator, "EF_COMPONENT_NAMES", ()))
	except Exception:
		return ("Generator", "Acceptor", "Transducer")


def experimental_frame_summary_text(metadata, model_label="", archive_path=""):
	"""Return readable details of a stored Experimental Frame."""
	metadata = metadata if isinstance(metadata, dict) else {}
	label = str(model_label or metadata.get("model_label") or "").strip()

	if not label and archive_path:
		label = os.path.splitext(os.path.basename(archive_path))[0]

	lines = []

	if label:
		model_class = str(metadata.get("model_class") or "").strip()
		title = _("Model: %s") % label

		if model_class and model_class != label:
			title += f" ({model_class})"

		lines.append(title)

	if archive_path:
		lines.append(_("Archive: %s") % archive_path)

	origin = _("AI-generated") if metadata.get("used_ai") else _("deterministic")
	lines.append(_("Experimental Frame: stored (%s)") % origin)
	duration = metadata.get("duration")

	if duration is not None:
		try:
			lines.append(_("EF duration: %s s") % f"{float(duration):g}")
		except (TypeError, ValueError):
			pass

	components = metadata.get("ef_components")

	if isinstance(components, dict) and components:
		names = [
			name for name in experimental_frame_component_names() if name in components
		]
		names.extend(
			str(name) for name in components if str(name) not in names and name
		)

		if names:
			lines.append(_("EF components: %s") % ", ".join(names))

	inputs = int(metadata.get("inputs", 0) or 0)
	outputs = int(metadata.get("outputs", 0) or 0)
	lines.append(_("Ports: %d input(s), %d output(s)") % (inputs, outputs))

	return "\n".join(lines)


class ExperimentalFramePreviewFrame(wx.Frame):
	"""Modeless window showing the stored Experimental Frame of a library model."""

	def __init__(
		self,
		parent,
		model_label,
		structure,
		metadata=None,
		archive_path="",
	):
		super().__init__(
			parent,
			title=_("Experimental Frame - %s") % model_label,
			style=wx.DEFAULT_FRAME_STYLE | wx.RESIZE_BORDER,
		)
		self.model_label = str(model_label or "")
		self.metadata = dict(metadata or {})
		self.archive_path = str(archive_path or "")
		self.structure = structure
		self.preview_panel = None
		self.SetMinSize((640, 460))
		self.SetSize((760, 560))

		main_sizer = wx.BoxSizer(wx.VERTICAL)
		self.summary_label = wx.StaticText(self, label="")
		main_sizer.Add(
			self.summary_label,
			0,
			wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP,
			8,
		)

		try:
			from CoupledStructurePreview import StructurePreviewPanel

			self.preview_panel = StructurePreviewPanel(self)
			main_sizer.Add(
				self.preview_panel,
				1,
				wx.EXPAND | wx.ALL,
				8,
			)
		except Exception as error:
			self.preview_panel = None
			self.error_label = wx.StaticText(
				self,
				label=_("Experimental Frame preview unavailable: %s") % error,
			)
			main_sizer.Add(self.error_label, 1, wx.EXPAND | wx.ALL, 8)

		footer = wx.BoxSizer(wx.HORIZONTAL)
		self.hint_label = wx.StaticText(
			self,
			label=_(
				"Drag a model to move it; drag the background to pan the diagram."
			),
		)
		footer.Add(self.hint_label, 0, wx.ALIGN_CENTER_VERTICAL)
		footer.AddStretchSpacer(1)
		self.close_button = wx.Button(self, wx.ID_CLOSE, _("Close"))
		self.close_button.Bind(wx.EVT_BUTTON, self._on_close)
		footer.Add(self.close_button, 0, wx.ALIGN_CENTER_VERTICAL)
		main_sizer.Add(
			footer,
			0,
			wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM,
			8,
		)

		self.SetSizer(main_sizer)
		self.Bind(wx.EVT_CLOSE, self._on_close)
		self.UpdateExperimentalFrame(
			model_label,
			structure,
			metadata,
			archive_path,
		)
		self.CentreOnParent()

	def UpdateExperimentalFrame(
		self,
		model_label,
		structure,
		metadata=None,
		archive_path="",
	):
		"""Replace the displayed model and Experimental Frame."""
		self.model_label = str(model_label or "")
		self.metadata = dict(metadata or {})
		self.archive_path = str(archive_path or "")
		self.structure = structure
		self.SetTitle(_("Experimental Frame - %s") % self.model_label)
		summary = experimental_frame_summary_text(
			self.metadata,
			self.model_label,
			self.archive_path,
		)
		self.summary_label.SetLabel(summary)
		width = max(200, self.GetClientSize().width - 24)
		self.summary_label.Wrap(width)

		if self.preview_panel is not None and structure is not None:
			self.preview_panel.SetStructure(structure)

		self.Layout()

	def GetSummary(self):
		"""Return the summary displayed above the Experimental Frame diagram."""
		return self.summary_label.GetLabel()

	def _on_close(self, event=None):
		"""Close and destroy the preview window."""
		if self and not self.IsBeingDeleted():
			self.Destroy()
