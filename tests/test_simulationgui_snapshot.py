# -*- coding: utf-8 -*- # noqa: UP009

## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
# test_simulationgui_snapshot.py --- GUI wiring for suspended simulations.
#                     --------------------------------
#                            Copyright (c) 2026
#                    L. CAPOCCHI (capocchi@univ-corse.fr)
#                SPE Lab - SISU Group - University of Corsica
#                     --------------------------------
# Version 1.0                                      last modified:  12/08/26
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##
#
# Checks the non-modal helpers used to resume a suspended simulation:
# ``SetSnapshotTarget`` / ``GetSnapshotTarget`` and ``SetResumeSnapshot``.
#
# Usage:
#     python tests/test_simulationgui_snapshot.py --autoclose
## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ## ##

import os

import wx

from ApplicationController import TestApp

# import after ApplicationController so that it initialises sys.path
from SimulationGUI import SimulationDialog  # type: ignore

app = TestApp(0)
frame = SimulationDialog(wx.Frame(None), wx.NewIdRef(), "Snapshot Test")

### the snapshot destination is normalised and returned as-is
project = os.path.join(os.path.abspath("."), "model0.dsp")
frame.SetSnapshotTarget(project)
assert frame.GetSnapshotTarget() == os.path.normpath(project)

### an explicitly set target wins over the diagram fallback
frame.SetSnapshotTarget(None)
assert frame.GetSnapshotTarget() is None

### resuming restores the saved simulation settings
frame.SetSnapshotTarget(project)
snapshot = {
	"mode": "exact",
	"clock": 5.0,
	"kernel": "PyDEVS",
	"settings": {
		"strategy": "bag-based",
		"ntl": True,
		"verbose": False,
		"prof": False,
		"dynamic_structure": False,
		"real_time": False,
		"final_time": 42.0,
	},
}
frame.SetResumeSnapshot(snapshot)

assert frame.resume_snapshot is snapshot
assert frame.ntl is True
assert frame.selected_strategy == "bag-based"
assert frame._value.GetValue() == "42.0"

### passing None clears the pending resume
frame.SetResumeSnapshot(None)
assert frame.resume_snapshot is None

print("OK test_simulationgui_snapshot")

# Run the test
app.RunTest(frame)
