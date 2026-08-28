# VL53L5CX on an ESP32, with a live viewer

An 8x8 time-of-flight depth sensor streaming over serial, plus a desktop viewer
that draws the frames as both a labelled 2D heatmap and a 3D point cloud.

Hardware is a **VL53L5CX-SATEL** (ST PCB4109A) wired to an **ESP32-WROOM-32
DevKit V1**. The sensor gives 64 zones of millimetre distance at up to 15 Hz.

## Layout

| Path | What it is |
| --- | --- |
| `vl53l5cx_esp32/` | Bring-up sketch. Prints a human-readable grid to the serial monitor. |
| `vl53l5cx_esp32_for_gui/` | Same sensor setup, but streams CSV frames for the viewer. |
| `tof_viewer.py` | The desktop viewer: 2D heatmap + 3D point cloud, CSV logging. |
| `setup_venv.sh` | Builds `.venv` with the viewer's dependencies and checks it works. |
| `run.sh` | Everyday entry point: sets up the venv if needed, then runs the viewer. |

## Wiring

```
SATEL 1 GND      -> GND
SATEL 2 IOVDD    -> 3V3
SATEL 3 AVDD     -> VIN (5 V, feeds the SATEL's on-board LDO)
SATEL 4 PWREN    -> GPIO2   (or straight to 3V3)
SATEL 5 LPn      -> GPIO4   (or straight to 3V3)
SATEL 6 SCL      -> GPIO22
SATEL 7 SDA      -> GPIO21
SATEL 8 I2C_RST  -> leave open (already pulled down on the board)
SATEL 9 INT      -> leave open, or GPIO34 for interrupt mode
```

Do not add external I2C pull-ups; the SATEL already carries 2.2k to IOVDD.
If `begin()` fails on the firmware upload it is usually a brown-out on AVDD —
add a 10-47 uF cap at the SATEL.

## Firmware

Needs the **SparkFun VL53L5CX Arduino Library** from the Library Manager.

Flash `vl53l5cx_esp32_for_gui/` to feed the viewer. Set `STREAM_CSV 0` in that
sketch if you would rather read a formatted grid in the serial monitor.

## Viewer

```sh
./run.sh --demo                 # synthetic data, no hardware needed
./run.sh --list                 # show attached serial ports
./run.sh --port /dev/ttyUSB0    # the real thing
```

`run.sh` creates `.venv` on first use, reuses it afterwards, and reinstalls if
`requirements.txt` changes. Pass `--recreate` to rebuild it from scratch. To
install without running, or to pin an interpreter, use `./setup_venv.sh
--python 3.12`.

Controls: near/far sliders set the colour range, *Show values* toggles the
per-zone numbers, *Pause* freezes the display, and *Log to CSV* writes every
frame to a timestamped file. The 3D pane needs PyOpenGL; without it the viewer
still runs 2D only.

## Wire format

One line per frame, 64 integers in millimetres, row-major, `-1` for a zone the
sensor could not resolve:

```
F,<z0>,<z1>,...,<z63>
```

Anything not starting with `F,` is ignored, so the sketch's boot banner and
error messages pass through the same port harmlessly.
