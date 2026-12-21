from ApplicationController import TestApp  
import os
import shutil
import tempfile
from CheckerGUI import CheckerGUI # type: ignore

MODEL_SOURCE = '''# -*- coding: utf-8 -*-
from DomainInterface import DomainBehavior
from DomainInterface.Object import Message


class SimpleCounter(DomainBehavior):
	def __init__(self):
		DomainBehavior.__init__(self)
		self.count = 0
		self.initPhase("IDLE", 0.5)

	def extTransition(self, *args):
		for port in self.IPorts:
			msg = self.peek(port, *args)
			if msg:
				self.count += 1
		self.holdIn("ACTIVE", 0.5)
		return self.getState()

	def intTransition(self):
		self.holdIn("ACTIVE", 0.5)
		return self.getState()

	def outputFnc(self):
		if len(self.OPorts) > 0:
			self.poke(self.OPorts[0], Message(self.count, self.timeNext))
		return {}

	def timeAdvance(self):
		return self.getSigma()

	def finish(self, msg):
		pass
'''

work_directory = tempfile.mkdtemp(prefix="checkergui_test_")
model_path = os.path.join(work_directory, "SimpleCounter.py")
with open(model_path, "w", encoding="utf-8") as stream:
	stream.write(MODEL_SOURCE)

# Données de test (adaptées à votre structure)
test_data = {
    1: ("Model1", "SyntaxError: invalid syntax", "15", ["author1@univ-corse.fr"], "/path/to/model1.py"),
    2: ("Model2", "NameError: name 'x' is not defined", "23", ["author2@univ-corse.fr"], "/path/to/model2.py"),
    3: ("Model3", "", "", [], "/path/to/model3.py"),
    4: ("SimpleCounter", "", "", [], model_path),
}

# Lancer l'application de test
app = TestApp(0)
frame = CheckerGUI(None, "CheckerGUI Test", test_data)

assert frame.list.GetColumnCount() >= 6
assert frame.GetAtomicModelInfos() == []
assert frame.deep_check_btn.IsEnabled()

model_info = {
	"label": "SimpleCounter",
	"python_path": model_path,
	"archive": "",
	"inputs": 1,
	"outputs": 1,
	"args": {},
}
results = frame.RunDeepCheck(
	[model_info],
	duration=1.0,
	timeout=60.0,
	store_ef=False,
	use_ai=False,
)
assert len(results) == 1 and results[0]["success"], results[0]["error"]

selected_row = -1
for row in range(frame.list.GetItemCount()):
	if frame.list.getColumnText(row, 4) == model_path:
		selected_row = row
		break
assert selected_row >= 0
frame.list.currentItem = selected_row
frame.UpdateDetails()

assert "OK" in frame.list.getColumnText(selected_row, 5)
assert "Simulation completed" in frame.log_ctrl.GetValue()
layout = frame.preview_panel.GetLayout()
assert layout is not None and len(layout["boxes"]) == 4

preview_structure = frame.OnPreviewExperimentalFrame()
assert preview_structure is not None

try:
	app.RunTest(frame)
finally:
	shutil.rmtree(work_directory, ignore_errors=True)
