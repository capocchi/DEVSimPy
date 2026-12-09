"""GUI smoke test for autolayout in a detached diagram frame.

Run with:
    python tests/test_detachedframe_autolayout.py --autoclose
"""

from ApplicationController import TestApp

import Container  # type: ignore
import Menu  # type: ignore
import wx
from DetachedFrame import DetachedFrame  # type: ignore


def main():
	app = TestApp(0)
	diagram = Container.Diagram()
	source = Container.Block("Source")
	target = Container.Block("Target")
	source.move(500, 0)
	diagram.AddShape(source)
	diagram.AddShape(target)

	connection = Container.ConnectionShape()
	connection.setInput(source, 0)
	connection.setOutput(target, 0)
	diagram.AddShape(connection)

	frame = DetachedFrame(None, -1, "Autolayout test", diagram)
	toolbar = frame.GetToolBar()
	assert toolbar.FindById(Menu.ID_AUTOLAYOUT_DIAGRAM) is not None
	assert toolbar.GetToolPos(Menu.ID_AUTOLAYOUT_DIAGRAM) == toolbar.GetToolPos(wx.ID_REDO) + 1

	frame.OnAutoLayout(None)
	current_diagram = frame.canvas.GetDiagram()
	blocks = {
		shape.label: shape
		for shape in current_diagram.GetShapeList()
		if isinstance(shape, Container.Block)
	}
	assert min(blocks["Source"].x) < min(blocks["Target"].x)
	assert len(frame.canvas.stockUndo) == 2

	assert frame.canvas.ApplyUndo()
	blocks = {
		shape.label: shape
		for shape in frame.canvas.GetDiagram().GetShapeList()
		if isinstance(shape, Container.Block)
	}
	assert min(blocks["Source"].x) > min(blocks["Target"].x)
	assert frame.canvas.ApplyRedo()

	current_diagram = frame.canvas.GetDiagram()
	blocks = {
		shape.label: shape
		for shape in current_diagram.GetShapeList()
		if isinstance(shape, Container.Block)
	}
	blocks["Source"].move(1000, 0)
	frame.OnAutoLayout(None)

	current_blocks = {
		shape.label: shape
		for shape in frame.canvas.GetDiagram().GetShapeList()
		if isinstance(shape, Container.Block)
	}
	assert min(current_blocks["Source"].x) < min(current_blocks["Target"].x)
	print("Detached-frame autolayout, redo, and repeat passed!")

	app.RunTest(frame)


if __name__ == "__main__":
	main()
