"""Test script for the atomic model state machine plug-in.

The script checks:

* the parsing of a DEVSimPy atomic model (phases and transitions);
* the code generation (generated blocks are stable and re-parsable);
* the *State machine* tab added to the atomic model code editor;
* the synchronization between the tab and the Python code page.

Usage:
    python test_state_machine.py --autoclose
    python test_state_machine.py --autoclose 10  # Auto-close after 10s delay
"""

import os
import shutil
import tempfile

import wx

from ApplicationController import TestApp

# import after ApplicationController that inits sys.path to avoid this import
import Editor
import Components
from PluginManager import PluginManager

import plugins.state_machine as state_machine

MODEL = """# -*- coding: utf-8 -*-

from DomainInterface import DomainBehavior


class Sample(DomainBehavior):
\t'''Sample atomic model.'''

\tdef __init__(self):
\t\tDomainBehavior.__init__(self)
\t\tself.initPhase('IDLE', INFINITY)

\tdef extTransition(self, *args):
\t\tif self.phaseIs('IDLE'):
\t\t\tself.holdIn('BUSY', 2.0)
\t\treturn self.getState()

\tdef intTransition(self):
\t\tif self.phaseIs('BUSY'):
\t\t\tself.holdIn('IDLE', 1.0)
\t\treturn self.getState()

\tdef timeAdvance(self):
\t\treturn self.getSigma()
"""

OTHER_MODEL = MODEL.replace("Sample", "Other").replace("IDLE", "WAIT").replace(
    "BUSY", "RUN"
)

# keep the settings/layout files of the plug-in inside a temporary directory
CONFIG_DIR = tempfile.mkdtemp(prefix="devsimpy_state_machine_")
state_machine._settings_path = lambda: os.path.join(CONFIG_DIR, "settings.json")
state_machine._layouts_path = lambda: os.path.join(CONFIG_DIR, "layouts.json")


def _write_model(name, code):
    """Write a model file and return its path."""
    path = os.path.join(CONFIG_DIR, name)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(code)
    return path


# ---------------------------------------------------------------------------
# Parsing / generation (no GUI)
# ---------------------------------------------------------------------------

machine = state_machine.parse_state_machine(MODEL)
assert machine.error == "", machine.error
assert machine.class_name == "Sample"
assert set(machine.states) == {"IDLE", "BUSY"}
assert machine.initial_state is not None
assert machine.initial_state.name == "IDLE"
assert machine.initial_state.initial_sigma == "INFINITY"

kinds = {
    (transition.source, transition.target, transition.kind)
    for transition in machine.transitions
}
assert kinds == {("IDLE", "BUSY", "external"), ("BUSY", "IDLE", "internal")}
assert all(transition.regenerable for transition in machine.transitions)

generated, report = state_machine.generate_into_source(MODEL, machine)
assert report
assert "# <state-machine:external>" in generated
assert "# </state-machine:external>" in generated
assert "# <state-machine:internal>" in generated
assert "self.holdIn('BUSY', 2.0)" in generated

reparsed = state_machine.parse_state_machine(generated)
assert reparsed.error == "", reparsed.error
assert len(reparsed.transitions) == len(machine.transitions)
assert all(transition.regenerable for transition in reparsed.transitions)
assert state_machine.generate_into_source(generated, reparsed)[0] == generated

### changing the initial phase updates the existing self.initPhase(...)
machine.set_initial("BUSY", "2.0")
changed, _ = state_machine.generate_into_source(MODEL, machine)
assert "self.initPhase('BUSY', 2.0)" in changed, changed
assert "self.initPhase('IDLE'" not in changed, changed

### passivateIn is normalized to holdIn(..., INFINITY)
passive_model = MODEL.replace(
    "self.holdIn('IDLE', 1.0)", "self.passivateIn('IDLE')"
)
passive_machine = state_machine.parse_state_machine(passive_model)
passive_code, _ = state_machine.generate_into_source(passive_model, passive_machine)
assert "self.holdIn('IDLE', INFINITY)" in passive_code, passive_code
assert "self.passivateIn('IDLE')" not in passive_code

### invalid code is reported and never written
broken = state_machine.parse_state_machine("class Broken(:\n")
assert broken.error


# ---------------------------------------------------------------------------
# GUI: the tab of an atomic model code editor
# ---------------------------------------------------------------------------

model_path = _write_model("sample.py", MODEL)
other_path = _write_model("other.py", OTHER_MODEL)

app = TestApp(0)
host = wx.Frame(None)

component = Components.DEVSComponent()
component.setDEVSPythonPath(model_path)
component.label = "Sample"

editor = Editor.GetEditor(
    host, wx.NewIdRef(), "State machine test", obj=component, file_type="block"
)
sizer = wx.BoxSizer(wx.VERTICAL)
sizer.Add(editor, 1, wx.EXPAND)
host.SetSizer(sizer)

editor.AddEditPage(os.path.basename(model_path), model_path)

titles = [editor.nb.GetPageText(index) for index in range(editor.nb.GetPageCount())]
assert state_machine.TAB_TITLE in titles, titles
assert editor.nb.GetPageCount() == 2

panel = editor.nb.GetPage(titles.index(state_machine.TAB_TITLE))
assert isinstance(panel, state_machine.StateMachinePanel)
assert panel.code_page is editor.nb.GetPage(0)
assert panel.machine.error == "", panel.machine.error
assert panel.machine.initial_state.name == "IDLE"
assert len(panel.machine.transitions) == 2

### the editor actions of DEVSimPy can keep using the current page
code_page = editor.nb.GetPage(0)
assert panel.IsModified() == bool(code_page.IsModified())
assert panel.isModified() == panel.IsModified()
assert panel.ContainError() is False
assert panel.GetFilename() == code_page.GetFilename()

### a coupled model never gets the tab
class _Coupled:
    python_path = model_path

    def isCMD(self):
        return True


editor.cb = _Coupled()
assert state_machine.ensure_state_machine_tab(editor) is None
editor.cb = component

### a disabled plug-in does not add the tab
PluginManager.disabled_plugin.append(state_machine.PLUGIN_NAME)
try:
    assert state_machine.ensure_state_machine_tab(editor) is None
finally:
    PluginManager.disabled_plugin.remove(state_machine.PLUGIN_NAME)

### graph -> code
panel.machine.ensure_state("DONE")
panel.machine.add_transition(
    state_machine.Transition(source="BUSY", target="DONE", sigma_code="5.0")
)
panel.machine.dirty = True
assert panel.apply_to_code(announce=False)

text = code_page.GetValue()
assert text.count("<state-machine:internal>") == 1
assert "self.holdIn('DONE', 5.0)" in text, text
assert "self.holdIn('BUSY', 2.0)" in text, text
assert state_machine.parse_state_machine(text).error == ""
assert not panel.machine.dirty
assert "DONE" in panel.machine.states

### code -> graph: switching back to the tab refreshes the graph from the code
code_page.Replace(0, code_page.GetLength(), text.replace("5.0", "9.0"))
editor.nb.SetSelection(titles.index(state_machine.TAB_TITLE))
assert editor.nb.GetCurrentPage() is panel
assert panel.machine.error == "", panel.machine.error
sigmas = {
    transition.sigma_code
    for transition in panel.machine.transitions
    if transition.target == "DONE"
}
assert sigmas == {"9.0"}, sigmas

### selecting another model of the canvas rebuilds the tab
other_component = Components.DEVSComponent()
other_component.setDEVSPythonPath(other_path)
other_component.label = "Other"


class _Subject:
    def __init__(self, model):
        self.model = model

    def GetState(self):
        return {"model": self.model}


### rebuilding while the code tab is current must not show the state machine
### tab during the page deletion (it crashes wxPython in the visibility handler)
editor.nb.SetSelection(0)
show_events = []
panel.Bind(
    wx.EVT_SHOW, lambda event: (show_events.append(event.IsShown()), event.Skip())
)
editor.update(_Subject(other_component))
assert True not in show_events, show_events

titles = [editor.nb.GetPageText(index) for index in range(editor.nb.GetPageCount())]
assert state_machine.TAB_TITLE in titles, titles
assert editor.nb.GetPageCount() == 2

panel = editor.nb.GetPage(titles.index(state_machine.TAB_TITLE))
assert panel.block is other_component
assert panel.machine.error == "", panel.machine.error
assert panel.machine.class_name == "Other"
assert panel.machine.initial_state.name == "WAIT"

### the tab is refreshed automatically (debounced) while it is displayed
other_code_page = editor.nb.GetPage(0)
panel.settings["refresh_delay_ms"] = 200
failures = []


def _check(condition, message=""):
    """Explicit test assertion that is not disabled by the -O flag."""

    if not condition:
        raise AssertionError(message)


def edit_code() -> None:
    """Simulate a code edition, then wait for the debounced refresh."""
    try:
        editor.nb.SetSelection(titles.index(state_machine.TAB_TITLE))
        _check(panel.IsShown())
        source = other_code_page.GetValue().replace("2.0", "7.5")
        other_code_page.Replace(0, other_code_page.GetLength(), source)
    except Exception as error:
        failures.append(error)
        app.ExitMainLoop()
        return

    wx.CallLater(600, check_auto_refresh)


def check_auto_refresh() -> None:
    """Check that the graph was refreshed from the code without any button."""
    try:
        _check(panel.machine.error == "", panel.machine.error)
        refreshed = {
            transition.sigma_code
            for transition in panel.machine.transitions
            if transition.target == "RUN"
        }
        _check(refreshed == {"7.5"}, refreshed)
        print("State machine plug-in: automatic refresh OK")

        ### a phase with no transition lives in the graph only, and survives
        panel.machine.ensure_state("ORPHAN")
        panel.machine.dirty = True
        panel.apply_to_code(announce=False)
        _check("ORPHAN" not in other_code_page.GetValue())
        _check("ORPHAN" in panel.machine.states)
        _check(panel.machine.pending_states == {"ORPHAN"})

        ### adding a transition stores the phase in the code
        panel.machine.add_transition(
            state_machine.Transition(source="ORPHAN", target="WAIT", sigma_code="1.0")
        )
        panel.apply_to_code(announce=False)
        _check("ORPHAN" in other_code_page.GetValue())
        _check(panel.machine.pending_states == set())
        print("State machine plug-in: phase storage OK")

        ### the AI assistant is greyed out and closed on the state machine tab
        editor.ai_assistant_item.Enable(True)
        editor.ai.Enable(True)
        editor.toolbar.EnableTool(editor.ai.GetId(), True)
        if not editor.editor_splitter.IsSplit():
            editor.ToggleAIAssistantPanel(None)
        _check(editor.editor_splitter.IsSplit())

        editor.nb.SetSelection(0)
        editor.nb.SetSelection(titles.index(state_machine.TAB_TITLE))

        _check(not editor.ai_assistant_item.IsEnabled())
        _check(not editor.ai.IsEnabled())
        _check(not editor.toolbar.GetToolEnabled(editor.ai.GetId()))
        _check(not editor.editor_splitter.IsSplit())
        _check(state_machine._("AI assistant disabled") in panel.status.GetLabel())
        print("State machine plug-in: AI assistant disabled OK")

        ### back on the code tab the assistant is available again
        editor.nb.SetSelection(0)
        _check(editor.ai_assistant_item.IsEnabled())
        _check(editor.ai.IsEnabled())
        _check(editor.toolbar.GetToolEnabled(editor.ai.GetId()))
    except Exception as error:
        failures.append(error)
        app.ExitMainLoop()
        return

    ### the assistant panel is reopened once the notebook is back on the code tab
    wx.CallLater(300, check_ai_restored)


def check_ai_restored() -> None:
    """Check the assistant is restored, then disable the plug-in."""
    try:
        _check(editor.editor_splitter.IsSplit())
        print("State machine plug-in: AI assistant restored OK")

        ### disabling the plug-in removes the tab
        state_machine.UnConfig()
        _check(editor.nb.GetPageCount() == 1)
        _check(state_machine.TAB_TITLE not in [
            editor.nb.GetPageText(index) for index in range(editor.nb.GetPageCount())
        ])
    except Exception as error:
        failures.append(error)
    finally:
        app.ExitMainLoop()


wx.CallLater(150, edit_code)

app.RunTest(host)

assert not failures, failures
shutil.rmtree(CONFIG_DIR, ignore_errors=True)
print("State machine plug-in test passed.")
