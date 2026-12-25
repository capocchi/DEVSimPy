"""Test script for Editor functionality.

Usage:
    python test_editor.py --autoclose
    python test_editor.py --autoclose 10  # Auto-close after 10s delay
"""

from tempfile import gettempdir  
import builtins
import hashlib
import os
import shutil
import tempfile
import threading
import zipfile
from types import SimpleNamespace

from ApplicationController import TestApp

from Editor import GetEditor # type: ignore
from AIFileContext import AIFileAttachment # type: ignore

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

# Run the test
fn = os.path.join(os.path.realpath(gettempdir()), 'test.py')
with open(fn, 'w') as f:
    f.write("Hello world !")

# app1 = TestApp(0)
# frame1 = GetEditor(None, -1, 'Test1')
# frame1.AddEditPage("Hello world", fn)
# frame1.SetPosition((100, 100))
# app1.RunTest(frame1)

app2 = TestApp(0)
frame2 = GetEditor(None, -1, 'Test', file_type='test')
frame2.AddEditPage("Hello world", fn)
frame2.AddEditPage("Hello world", fn)
frame2.SetPosition((200, 200))
frame2.ai_assistant_panel.mode_choice.SetSelection(1)
frame2.ai_assistant_panel._on_mode_changed(None)
assert builtins.PARAMS_IA["AI_EDITOR_MODE"] == 1
frame2.ai_assistant_panel.mode_choice.SetSelection(0)
frame2.ai_assistant_panel._on_mode_changed(None)
assert builtins.PARAMS_IA["AI_EDITOR_MODE"] == 0
frame2.ToggleAIAssistantPanel(None)
assert frame2.editor_splitter.IsSplit()
assert frame2.ai_assistant_item.IsChecked()
frame2.ToggleAIAssistantPanel(None)
assert not frame2.editor_splitter.IsSplit()
assert not frame2.ai_assistant_item.IsChecked()

# File attachment UI of the AI assistant panel
panel = frame2.ai_assistant_panel
assert hasattr(panel, "attach_button")
assert panel.attachments_label.GetLabel() == "No file attached."
assert not panel.clear_attachments_button.IsEnabled()

panel._attachments = [AIFileAttachment(fn, "Attached code specification")]
panel._refresh_attachments()
assert "1 file(s)" in panel.attachments_label.GetLabel()
assert panel.clear_attachments_button.IsEnabled()

panel._attachments = []
panel._refresh_attachments()
assert not panel.clear_attachments_button.IsEnabled()

# Experimental Frame panel: diagram, simulation result and code-change invalidation
import AtomicModelValidator as validator  # type: ignore

ef_work_directory = tempfile.mkdtemp(prefix="editor_ef_test_")
try:
    model_path = os.path.join(ef_work_directory, "SimpleCounter.py")
    with open(model_path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(MODEL_SOURCE)

    frame2.cb = SimpleNamespace(
        label="SimpleCounter",
        python_path=model_path,
        model_path=ef_work_directory,
        input=1,
        output=1,
        args={},
    )
    frame2.AddEditPage("SimpleCounter", model_path)
    model_page = frame2.nb.GetPage(frame2.nb.GetPageCount() - 1)
    assert model_page.GetFilename() == model_path
    ef_panel = frame2.experimental_frame_panel

    assert not frame2.experimental_frame_splitter.IsSplit()
    assert not frame2.experimental_frame_item.IsChecked()
    frame2.ToggleExperimentalFramePanel(None)
    assert frame2.experimental_frame_splitter.IsSplit()
    assert frame2.experimental_frame_item.IsChecked()
    assert ef_panel.preview_panel is not None
    layout = ef_panel.preview_panel.GetLayout()
    assert layout is not None and len(layout["boxes"]) == 4
    assert "No simulation result" in ef_panel.log_ctrl.GetValue()
    frame2.ToggleExperimentalFramePanel(None)
    assert not frame2.experimental_frame_splitter.IsSplit()
    assert not frame2.experimental_frame_item.IsChecked()
    frame2.ToggleExperimentalFramePanel(None)

    ### The current editor code is simulated, even when it is invalid and
    ### differs from the valid file on disk.
    model_page.SetValue("class Broken(DomainBehavior)\n\tpass\n")
    invalid_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=False,
    )
    assert invalid_result["success"] is False
    assert invalid_result["status"] == "failed"
    assert "SyntaxError" in invalid_result["error"]
    assert invalid_result["editor_source_sha256"] == hashlib.sha256(
        model_page.GetValue().encode("utf-8")
    ).hexdigest()
    assert "SyntaxError" in ef_panel.log_ctrl.GetValue()

    ### Valid editor code is simulated and its log is displayed in the panel.
    model_page.SetValue(MODEL_SOURCE)
    valid_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=False,
    )
    assert valid_result["success"] is True, valid_result["error"]
    assert "Simulation completed" in ef_panel.log_ctrl.GetValue()
    assert "Simulation succeeded" in ef_panel.status_label.GetLabel()
    assert ef_panel.preview_panel.GetLayout() is not None

    ### The simulation trace explains events generated and what the
    ### Transducer analyzes.
    trace_text = ef_panel.trace_ctrl.GetValue()
    assert "Experimental Frame simulation trace" in trace_text
    assert "Generator" in trace_text
    assert "Acceptor" in trace_text
    assert "Transducer" in trace_text
    assert "Events generated by Generator" in trace_text
    assert "Outputs collected by Acceptor" in trace_text
    assert "Transducer measurements (what it analyzes)" in trace_text
    assert valid_result["trace"]["events"]
    assert valid_result["trace"]["summary"]["system_outputs"]
    assert valid_result["trace_text"] == trace_text

    ### Editing the model code invalidates the previous simulation result.
    model_page.AddText("\n# modified\n")
    assert ef_panel._stale is True
    assert "Code changed" in ef_panel.status_label.GetLabel()

    ### Experimental Frame models can be viewed and edited from the panel.
    model_page.SetValue(MODEL_SOURCE)
    default_generator = ef_panel._default_ef_components()["Generator"]
    assert ef_panel.ef_code_editor is not None
    assert "class Generator(DomainBehavior):" in ef_panel.ef_code_editor.GetValue()
    ef_panel.ef_component_choice.SetSelection(1)
    ef_panel._on_ef_component_changed(None)
    assert "class Acceptor(DomainBehavior):" in ef_panel.ef_code_editor.GetValue()
    ef_panel.ef_component_choice.SetSelection(2)
    ef_panel._on_ef_component_changed(None)
    assert "class Transducer(DomainBehavior):" in ef_panel.ef_code_editor.GetValue()
    ef_panel.ef_component_choice.SetSelection(0)
    ef_panel._on_ef_component_changed(None)
    assert "Message(1.0, self.timeNext)" in ef_panel.ef_code_editor.GetValue()

    ### Invalid Experimental Frame code is rejected without changing the preview.
    previous_components = dict(ef_panel._ef_components_loaded)
    ef_panel.ef_code_editor.SetValue("class Generator(DomainBehavior)\n\tpass\n")
    assert ef_panel._on_apply_ef_code(None) is False
    assert "Invalid Experimental Frame Generator code" in (
        ef_panel.ef_code_status_label.GetLabel()
    )
    assert ef_panel._ef_components_override is None
    assert ef_panel._ef_components_loaded == previous_components

    ### Applying edited Generator code changes the simulated events and trace.
    edited_generator = default_generator.replace(
        "Message(1.0, self.timeNext)",
        "Message(42.0, self.timeNext)",
    )
    assert edited_generator != default_generator
    ef_panel.ef_code_editor.SetValue(edited_generator)
    assert ef_panel._on_apply_ef_code(None) is True
    assert "Applied Generator code" in ef_panel.ef_code_status_label.GetLabel()
    assert ef_panel._stale is True
    edited_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=False,
    )
    assert edited_result["success"] is True, edited_result["error"]
    assert edited_result["cache"] == "edited"
    assert any(
        message.get("value") == 42.0
        for message in edited_result["trace"]["summary"]["generator_outputs"]
    )
    assert "42.0" in edited_result["trace_text"]
    assert "42.0" in ef_panel.trace_ctrl.GetValue()

    ### Resetting the Generator code restores the deterministic behavior.
    assert ef_panel._on_reset_ef_code(None) is True
    assert "Message(1.0, self.timeNext)" in ef_panel.ef_code_editor.GetValue()
    reset_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=False,
    )
    assert reset_result["success"] is True, reset_result["error"]
    assert all(
        message.get("value") != 42.0
        for message in reset_result["trace"]["summary"]["generator_outputs"]
    )

    ### Stopping a check is reported in the panel.
    stop_event = threading.Event()
    stop_event.set()
    stopped_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=False,
        stop_event=stop_event,
    )
    assert stopped_result["status"] == "cancelled"
    assert "Simulation stopped." in ef_panel.status_label.GetLabel()

    ### Archive metadata is only stored when the archived model source matches
    ### the current editor code.
    archive_path = os.path.join(ef_work_directory, "SimpleCounter.amd")
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("SimpleCounter.py", MODEL_SOURCE.encode("utf-8"))
        zf.writestr("DEVSimPyModel.dat", b"")

    frame2.cb = SimpleNamespace(
        label="SimpleCounter",
        python_path=os.path.join(archive_path, "SimpleCounter.py"),
        model_path=archive_path,
        input=1,
        output=1,
        args={},
    )
    frame2.AddEditPage("Archive SimpleCounter", frame2.cb.python_path)
    archive_page = frame2.nb.GetPage(frame2.nb.GetPageCount() - 1)
    snapshot = ef_panel._model_snapshot()
    assert snapshot is not None
    assert snapshot["archive"] == archive_path
    assert "class SimpleCounter" in snapshot["source"]

    archive_page.SetValue(MODEL_SOURCE + "\n# unsaved edit\n")
    unsaved_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=True,
    )
    assert unsaved_result["success"] is True, unsaved_result["error"]
    assert "not stored" in unsaved_result["log"]
    with zipfile.ZipFile(archive_path, "r") as zf:
        assert validator.EF_METADATA_FILE not in zf.namelist()

    archive_page.SetValue(MODEL_SOURCE)
    stored_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=True,
    )
    assert stored_result["success"] is True, stored_result["error"]
    assert "Experimental Frame stored" in stored_result["log"]
    assert validator.cached_experimental_frame(snapshot["model_info"]) is not None

    ### Edited Experimental Frame code is stored in the archive and reused.
    ef_panel.ef_component_choice.SetSelection(0)
    ef_panel._on_ef_component_changed(None)
    ef_panel.ef_code_editor.SetValue(edited_generator)
    assert ef_panel._on_apply_ef_code(None) is True
    edited_stored_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=True,
    )
    assert edited_stored_result["success"] is True, edited_stored_result["error"]
    assert "Experimental Frame stored" in edited_stored_result["log"]
    metadata = validator.cached_experimental_frame(snapshot["model_info"])
    assert metadata is not None
    assert "42.0" in metadata["ef_components"]["Generator"]
    reused_result = ef_panel.RunExperimentalFrame(
        duration=1.0,
        timeout=60.0,
        store_ef=False,
    )
    assert reused_result["success"] is True, reused_result["error"]
    assert reused_result["cache"] == "hit"
    assert any(
        message.get("value") == 42.0
        for message in reused_result["trace"]["summary"]["generator_outputs"]
    )
finally:
    shutil.rmtree(ef_work_directory, ignore_errors=True)

print("Editor Experimental Frame panel tests passed.")
app2.RunTest(frame2)

# frame3 = GetEditor(None, -1, 'Test3', None, file_type='block')
# frame3.AddEditPage("Hello world", fn)
# frame3.SetPosition((300, 300))
# frame3.Show()