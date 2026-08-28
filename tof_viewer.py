#!/usr/bin/env python3
"""
Live 2D + 3D viewer for a VL53L5CX streaming over serial.

Expects one frame per line from the ESP32:

    F,<z0>,<z1>,...,<z63>

64 integers in millimetres, row-major, -1 for an invalid zone. Anything on the
port that does not start with "F," is ignored, so the sketch's boot banner and
error messages pass through harmlessly.

    pip install pyqtgraph pyserial numpy PyQt5 PyOpenGL

    ./tof_viewer.py --list
    ./tof_viewer.py --port /dev/ttyUSB0
    ./tof_viewer.py --demo          # synthetic data, no hardware needed
"""

import argparse
import math
import sys
import time

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets

try:
    import pyqtgraph.opengl as gl
    HAVE_GL = True
except Exception:
    HAVE_GL = False

try:
    import serial
    import serial.tools.list_ports
    HAVE_SERIAL = True
except Exception:
    HAVE_SERIAL = False


GRID = 8          # 8x8 zones
FOV_DEG = 45.0    # square FoV of the VL53L5CX (63 deg diagonal)
MAX_MM = 4000     # sensor's spec range


# ------------------------------------------------------------------ geometry --

def zone_directions(n=GRID, fov_deg=FOV_DEG):
    """Unit vector pointing at the centre of each zone, shape (n, n, 3).

    Pinhole model: the FoV is split evenly in angle, so the tangent of each
    zone's centre angle gives its position on the z=1 plane. Row 0 is the top
    of the image, which is +Y in the 3D view.
    """
    half = math.radians(fov_deg) / 2.0
    edges = np.linspace(-half, half, n + 1)
    centres = 0.5 * (edges[:-1] + edges[1:])
    t = np.tan(centres)

    u, v = np.meshgrid(t, t)              # u[row, col] across, v[row, col] down
    w = np.ones_like(u)
    vec = np.stack([u, -v, w], axis=-1)   # -v so row 0 ends up above the axis
    vec /= np.linalg.norm(vec, axis=-1, keepdims=True)
    return vec.astype(np.float32)


DIRS = zone_directions()


def parse_frame(line, n=GRID):
    """Return an (n, n) float array in mm, NaN where invalid, or None."""
    if not line.startswith("F,"):
        return None
    parts = line[2:].split(",")
    if len(parts) != n * n:
        return None
    try:
        vals = np.array([int(p) for p in parts], dtype=np.float32)
    except ValueError:
        return None
    vals[vals < 0] = np.nan
    return vals.reshape(n, n)


# -------------------------------------------------------------- data sources --

class SerialReader(QtCore.QThread):
    frame_ready = QtCore.Signal(object)
    status = QtCore.Signal(str)

    def __init__(self, port, baud, parent=None):
        super().__init__(parent)
        self.port = port
        self.baud = baud
        self._running = True

    def run(self):
        try:
            # Build the port by hand so we can drop DTR/RTS before opening.
            # Leaving them asserted yanks EN/BOOT and reboots the DevKit every
            # time the viewer starts, costing a few seconds of re-init.
            ser = serial.Serial()
            ser.port = self.port
            ser.baudrate = self.baud
            ser.timeout = 0.2
            ser.dtr = False
            ser.rts = False
            ser.open()
        except Exception as exc:
            self.status.emit(f"Cannot open {self.port}: {exc}")
            return

        self.status.emit(f"Reading {self.port} at {self.baud}")
        try:
            while self._running:
                raw = ser.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="ignore").strip()
                frame = parse_frame(line)
                if frame is not None:
                    self.frame_ready.emit(frame)
        except Exception as exc:
            self.status.emit(f"Serial error: {exc}")
        finally:
            ser.close()

    def stop(self):
        self._running = False
        self.wait(1000)


class DemoSource(QtCore.QObject):
    """Synthetic scene so the GUI can be checked without hardware."""

    frame_ready = QtCore.Signal(object)
    status = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.t0 = time.time()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.status.emit("Demo mode: synthetic data, no serial port open")
        self.timer.start(66)   # ~15 Hz, matching the sensor

    def stop(self):
        self.timer.stop()

    def _tick(self):
        t = time.time() - self.t0
        # A flat wall at 2 m with a blob orbiting in front of it.
        wall = np.full((GRID, GRID), 2000.0, dtype=np.float32)
        cx = 3.5 + 2.5 * math.cos(t * 0.8)
        cy = 3.5 + 2.5 * math.sin(t * 0.8)
        rows, cols = np.mgrid[0:GRID, 0:GRID]
        d2 = (cols - cx) ** 2 + (rows - cy) ** 2
        blob = np.exp(-d2 / 2.0) * 1300.0
        frame = wall - blob + np.random.normal(0, 12, (GRID, GRID))
        frame[np.random.random((GRID, GRID)) < 0.03] = np.nan
        self.frame_ready.emit(frame.astype(np.float32))


# ---------------------------------------------------------------------- view --

class Viewer(QtWidgets.QMainWindow):
    def __init__(self, source, source_label):
        super().__init__()
        self.setWindowTitle(f"VL53L5CX viewer - {source_label}")
        self.resize(1180, 640)

        self.lut = pg.colormap.get("inferno").getLookupTable(0.0, 1.0, 256)
        self.paused = False
        self.frame = None
        self.log_file = None
        self._times = []

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)

        panes = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        panes.addWidget(self._build_2d())
        if HAVE_GL:
            panes.addWidget(self._build_3d())
            panes.setSizes([520, 640])
        outer.addWidget(panes, 1)
        outer.addLayout(self._build_controls())

        self.status_bar = self.statusBar()
        if not HAVE_GL:
            self.status_bar.showMessage("pyqtgraph.opengl unavailable, 2D only")

        self.source = source
        self.source.frame_ready.connect(self.on_frame)
        self.source.status.connect(self.status_bar.showMessage)

    # -- widgets ------------------------------------------------------------

    def _build_2d(self):
        self.glw = pg.GraphicsLayoutWidget()
        self.vb = self.glw.addViewBox(lockAspect=True, enableMouse=False)
        self.vb.invertY(True)
        self.img = pg.ImageItem(axisOrder="row-major")
        self.vb.addItem(self.img)
        self.vb.setRange(QtCore.QRectF(0, 0, GRID, GRID), padding=0.02)

        self.labels = []
        for row in range(GRID):
            for col in range(GRID):
                txt = pg.TextItem("", color=(230, 230, 230), anchor=(0.5, 0.5))
                txt.setPos(col + 0.5, row + 0.5)
                font = txt.textItem.font()
                font.setPointSize(8)
                txt.setFont(font)
                self.vb.addItem(txt)
                self.labels.append(txt)
        return self.glw

    def _build_3d(self):
        self.view3d = gl.GLViewWidget()
        self.view3d.setCameraPosition(distance=4.0, elevation=18, azimuth=-90)

        grid = gl.GLGridItem()
        grid.setSize(8, 8)
        grid.setSpacing(0.5, 0.5)
        grid.rotate(90, 1, 0, 0)     # stand it up as the ground plane
        grid.translate(0, -1.0, 2.0)
        self.view3d.addItem(grid)

        self.cloud = gl.GLScatterPlotItem(
            pos=np.zeros((1, 3), dtype=np.float32),
            size=0.06,
            pxMode=False,
        )
        self.view3d.addItem(self.cloud)

        # Frustum edges, so you can see where the sensor is looking from.
        corners = DIRS[[0, 0, -1, -1], [0, -1, -1, 0]] * 4.0
        segs = []
        for c in corners:
            segs += [[0, 0, 0], c]
        for i in range(4):
            segs += [corners[i], corners[(i + 1) % 4]]
        frustum = gl.GLLinePlotItem(
            pos=np.array(segs, dtype=np.float32),
            color=(0.4, 0.4, 0.45, 0.6),
            mode="lines",
            width=1,
        )
        self.view3d.addItem(frustum)
        return self.view3d

    def _build_controls(self):
        row = QtWidgets.QHBoxLayout()

        self.lo = QtWidgets.QSpinBox()
        self.lo.setRange(0, MAX_MM)
        self.lo.setValue(0)
        self.lo.setSingleStep(50)
        self.lo.setSuffix(" mm")

        self.hi = QtWidgets.QSpinBox()
        self.hi.setRange(50, MAX_MM)
        self.hi.setValue(2500)
        self.hi.setSingleStep(50)
        self.hi.setSuffix(" mm")

        self.show_values = QtWidgets.QCheckBox("Show values")
        self.show_values.setChecked(True)

        self.pause_btn = QtWidgets.QPushButton("Pause")
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._on_pause)

        self.log_btn = QtWidgets.QPushButton("Log to CSV")
        self.log_btn.setCheckable(True)
        self.log_btn.toggled.connect(self._on_log)

        row.addWidget(QtWidgets.QLabel("Near"))
        row.addWidget(self.lo)
        row.addWidget(QtWidgets.QLabel("Far"))
        row.addWidget(self.hi)
        row.addWidget(self.show_values)
        row.addStretch(1)
        row.addWidget(self.pause_btn)
        row.addWidget(self.log_btn)
        return row

    # -- behaviour ----------------------------------------------------------

    def _on_pause(self, on):
        self.paused = on
        self.pause_btn.setText("Resume" if on else "Pause")

    def _on_log(self, on):
        if on:
            name = time.strftime("tof_%Y%m%d_%H%M%S.csv")
            self.log_file = open(name, "w")
            self.log_file.write("t," + ",".join(f"z{i}" for i in range(64)) + "\n")
            self.status_bar.showMessage(f"Logging to {name}")
            self.log_btn.setText("Stop logging")
        else:
            if self.log_file:
                self.log_file.close()
                self.log_file = None
            self.log_btn.setText("Log to CSV")

    def on_frame(self, frame):
        self._times.append(time.time())
        if len(self._times) > 30:
            self._times.pop(0)

        if self.log_file:
            flat = np.nan_to_num(frame, nan=-1).astype(int).ravel()
            self.log_file.write(
                f"{time.time():.4f}," + ",".join(str(v) for v in flat) + "\n"
            )

        if self.paused:
            return
        self.frame = frame
        self._draw()

    def _draw(self):
        frame = self.frame
        lo, hi = float(self.lo.value()), float(self.hi.value())
        if hi <= lo:
            hi = lo + 1.0

        valid = np.isfinite(frame)
        norm = np.clip((np.nan_to_num(frame, nan=lo) - lo) / (hi - lo), 0.0, 1.0)
        idx = (norm * 255).astype(np.int32)

        rgba = np.zeros(frame.shape + (4,), dtype=np.ubyte)
        rgba[valid, :3] = self.lut[idx[valid]]
        rgba[valid, 3] = 255
        rgba[~valid] = (35, 35, 38, 255)
        self.img.setImage(rgba, autoLevels=False)

        show = self.show_values.isChecked()
        for i, txt in enumerate(self.labels):
            row, col = divmod(i, GRID)
            if show and valid[row, col]:
                txt.setText(f"{int(frame[row, col])}")
                # dark text on the bright end of the ramp stays readable
                shade = 20 if norm[row, col] > 0.6 else 235
                txt.setColor((shade, shade, shade))
            else:
                txt.setText("")

        if HAVE_GL:
            pts = DIRS[valid] * (frame[valid, None] / 1000.0)
            if len(pts) == 0:
                self.cloud.setData(pos=np.zeros((1, 3), dtype=np.float32))
            else:
                cols = self.lut[idx[valid]].astype(np.float32) / 255.0
                cols = np.hstack([cols, np.ones((len(cols), 1), dtype=np.float32)])
                self.cloud.setData(pos=pts.astype(np.float32), color=cols)

        if len(self._times) > 1:
            fps = (len(self._times) - 1) / (self._times[-1] - self._times[0])
            n_valid = int(valid.sum())
            self.status_bar.showMessage(f"{fps:4.1f} Hz   {n_valid}/64 valid zones")

    def closeEvent(self, event):
        if self.log_file:
            self.log_file.close()
        self.source.stop()
        event.accept()


# ---------------------------------------------------------------------- main --

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--demo", action="store_true", help="synthetic data")
    ap.add_argument("--list", action="store_true", help="list serial ports and exit")
    args = ap.parse_args()

    if args.list:
        if not HAVE_SERIAL:
            print("pyserial not installed")
            return 1
        ports = list(serial.tools.list_ports.comports())
        if not ports:
            print("No serial ports found.")
        for p in ports:
            print(f"{p.device}\t{p.description}")
        return 0

    pg.setConfigOptions(antialias=True, imageAxisOrder="row-major")
    app = QtWidgets.QApplication(sys.argv)

    if args.demo:
        source = DemoSource()
        label = "demo"
    else:
        if not HAVE_SERIAL:
            print("pyserial not installed: pip install pyserial")
            return 1
        source = SerialReader(args.port, args.baud)
        label = args.port

    win = Viewer(source, label)
    win.show()
    source.start()
    return app.exec_() if hasattr(app, "exec_") else app.exec()


if __name__ == "__main__":
    sys.exit(main())
