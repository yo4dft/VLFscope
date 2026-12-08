import os
os.environ["PYQTGRAPH_QT_LIB"] = "PyQt5"

import sys
import queue
import sqlite3
import time
import numpy as np
import sounddevice as sd
import pyqtgraph as pg
from PyQt5 import QtWidgets, QtCore, QtGui
from scipy import signal

from config import *
from dsp import spectrum_db, estimate_noise_and_snr, DigitalFilter, demodulate
from recorder import FourChannelRecorder
from station_database import StationDatabase
from sid_display import smooth_sid_samples


class VLFAnalyzer(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VLFscope 2.3.26 — VLF Spectrum & SID Monitor")
        self.resize(1550, 1120)
        self.q = queue.Queue(maxsize=64)
        self.stream = None
        self.running = False
        self.recording = False
        self.recorder = FourChannelRecorder()
        self.rate_value = DEFAULT_RATE
        self.fft_size = DEFAULT_FFT
        self.buf = np.zeros((self.fft_size, CHANNELS), np.float32)
        self.collected = 0
        self.wf_top = np.full((WATERFALL_ROWS, self.fft_size // 2 + 1), -120., np.float32)
        self.wf_zoom = np.full_like(self.wf_top, -120.)
        self.avg_db = None
        self.filter = DigitalFilter()
        self.station_db = StationDatabase(os.path.join(os.path.dirname(__file__), "vlf_stations.csv"))
        self.station_marker_items = []
        self.last_audio = np.zeros(2048, np.float32)
        self.last_freq = None
        self.last_db = None
        self.cursor_frequency = None
        self.sid_db_path = os.path.join(os.path.dirname(__file__), "sid_history.sqlite")
        self.sid_last_sample = 0.0
        self.sid_display_mode = "RAW"
        self.sid_smoothing_minutes = 5
        self.sid_frequencies_hz = [20000.0, 23400.0, 30000.0]
        self._init_sid_database()
        self._build_ui()
        # Build station markers on startup as well as after sample-rate changes.
        self._build_station_markers()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.update_view)
        self.timer.start(UPDATE_MS)
        self.sid_timer = QtCore.QTimer(self)
        self.sid_timer.timeout.connect(self._sid_sample)
        self.sid_timer.start(10000)  # 10 second sampling interval
        self._refresh_sid_plot()

    def _init_sid_database(self):
        with sqlite3.connect(self.sid_db_path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS sid_samples (timestamp REAL NOT NULL, slot INTEGER NOT NULL, channel INTEGER NOT NULL, frequency_hz REAL NOT NULL, amplitude_dbfs REAL NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_sid_time ON sid_samples(timestamp)")
            db.commit()

    def _sid_display_mode_changed(self, mode):
        self.sid_display_mode = mode
        for widget_name in ("sid_mode_combo", "sid_window_mode_combo"):
            widget = getattr(self, widget_name, None)
            if widget is not None and widget.currentText() != mode:
                blocker = QtCore.QSignalBlocker(widget)
                widget.setCurrentText(mode)
                del blocker
        self._update_sid_control_states()
        self._refresh_sid_plot()

    def _sid_smoothing_changed(self, value):
        try:
            minutes = int(str(value).split()[0])
        except (ValueError, IndexError):
            minutes = 5
        self.sid_smoothing_minutes = minutes
        label = f"{minutes} min"
        for widget_name in ("sid_smooth_combo", "sid_window_smooth_combo"):
            widget = getattr(self, widget_name, None)
            if widget is not None and widget.currentText() != label:
                blocker = QtCore.QSignalBlocker(widget)
                widget.setCurrentText(label)
                del blocker
        self._refresh_sid_plot()

    def _update_sid_control_states(self):
        enabled = self.sid_display_mode == "SMOOTH"
        for widget_name in ("sid_smooth_combo", "sid_window_smooth_combo"):
            widget = getattr(self, widget_name, None)
            if widget is not None:
                widget.setEnabled(enabled)

    def _sid_frequency_changed(self, *_):
        self.sid_frequencies_hz = [w.value() * 1000.0 for w in self.sid_freq_controls]
        self._refresh_sid_plot()

    def _sid_sample(self):
        """Store one nearest-FFT-bin amplitude per configured frequency every 10 seconds."""
        if not self.running or self.last_freq is None or self.last_db is None:
            return
        now = time.time()
        ch = self.channel.currentIndex()
        rows = []
        for slot, freq_hz in enumerate(self.sid_frequencies_hz):
            if freq_hz < 0 or freq_hz > min(48000.0, self.rate_value / 2.0):
                continue
            idx = int(np.argmin(np.abs(self.last_freq - freq_hz)))
            rows.append((now, slot, ch, float(freq_hz), float(self.last_db[idx, ch])))
        if rows:
            with sqlite3.connect(self.sid_db_path) as db:
                db.executemany("INSERT INTO sid_samples VALUES (?, ?, ?, ?, ?)", rows)
                db.execute("DELETE FROM sid_samples WHERE timestamp < ?", (now - 86400.0,))
                db.commit()
            self.sid_status.setText(f"SID: last sample {time.strftime('%H:%M:%S')} — CH{ch+1}; last 24 hours retained")
            self._refresh_sid_plot()

    def _open_sid_window(self):
        if getattr(self, "sid_window", None) is not None and self.sid_window.isVisible():
            self.sid_window.raise_()
            self.sid_window.activateWindow()
            return

        self.sid_window = QtWidgets.QMainWindow(self)
        self.sid_window.setWindowTitle("VLFscope — SID graph")
        self.sid_window.resize(1100, 650)
        panel = QtWidgets.QWidget()
        panel_layout = QtWidgets.QVBoxLayout(panel)
        self.sid_window_sid_cursor_label = QtWidgets.QLabel(
            "Cursor: move over the graph to inspect time and amplitude")
        panel_layout.addWidget(self.sid_window_sid_cursor_label)
        sid_window_controls = QtWidgets.QHBoxLayout()
        sid_window_controls.addWidget(QtWidgets.QLabel("SID view"))
        self.sid_window_mode_combo = self._combo(["RAW", "SMOOTH"], self.sid_display_mode)
        sid_window_controls.addWidget(self.sid_window_mode_combo)
        sid_window_controls.addWidget(QtWidgets.QLabel("Smoothing"))
        self.sid_window_smooth_combo = self._combo(
            ["1 min", "5 min", "10 min", "30 min"], f"{self.sid_smoothing_minutes} min")
        sid_window_controls.addWidget(self.sid_window_smooth_combo)
        sid_window_controls.addStretch(1)
        panel_layout.addLayout(sid_window_controls)
        self.sid_window_mode_combo.currentTextChanged.connect(self._sid_display_mode_changed)
        self.sid_window_smooth_combo.currentTextChanged.connect(self._sid_smoothing_changed)
        self._update_sid_control_states()
        plot = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem(orientation="bottom")},
                             title="SID RECORDER — last 24 hours")
        plot.setLabel("bottom", "Ora")
        plot.setLabel("left", "Amplitude", units="dBFS")
        plot.showGrid(x=True, y=True, alpha=.3)
        plot.addLegend()
        plot.setYRange(-160, 0)
        self.sid_window_sid_plot = plot
        self.sid_window_sid_curves = [
            plot.plot(pen=self.sid_pens[i], connect="finite", name=f"SID {i+1}")
            for i in range(3)
        ]
        plot.setXRange(time.time() - 86400.0, time.time(), padding=0)
        plot.getPlotItem().setClipToView(True)
        plot.getPlotItem().setDownsampling(auto=True, mode="peak")
        plot.scene().sigMouseMoved.connect(self._sid_cursor_moved)
        panel_layout.addWidget(plot, 1)
        self.sid_window.setCentralWidget(panel)
        for i, toggle in enumerate(self.sid_visibility):
            self.sid_window_sid_curves[i].setVisible(toggle.isChecked())
        self._refresh_sid_plot()
        self.sid_window.show()

    def _set_sid_visibility(self, index, visible):
        """Show or hide one SID trace in both synchronized plots."""
        if hasattr(self, "sid_curves"):
            self.sid_curves[index].setVisible(visible)
        expanded = getattr(self, "sid_window_sid_curves", None)
        if expanded:
            expanded[index].setVisible(visible)

    def _sid_cursor_moved(self, scene_pos):
        """Display the nearest recorded SID sample under the mouse cursor."""
        plot = self.sender()
        if plot is None:
            return
        try:
            in_expanded = (getattr(self, "sid_window_sid_plot", None) is not None
                           and plot is self.sid_window_sid_plot.scene())
            view = self.sid_window_sid_plot if in_expanded else self.sid_plot
            if not view.sceneBoundingRect().contains(scene_pos):
                return
            point = view.plotItem.vb.mapSceneToView(scene_pos)
            stamp = float(point.x())
            with sqlite3.connect(self.sid_db_path) as db:
                row = db.execute(
                    "SELECT slot, timestamp, amplitude_dbfs FROM sid_samples "
                    "WHERE channel=? AND timestamp BETWEEN ? AND ? "
                    "ORDER BY ABS(timestamp-?) LIMIT 1",
                    (self.channel.currentIndex(), stamp - 30.0, stamp + 30.0, stamp)
                ).fetchone()
            if row:
                slot, sample_time, amplitude = row
                label = (f"SID {slot+1} | {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(sample_time))} "
                         f"| {amplitude:.1f} dBFS")
                target_label = (self.sid_window_sid_cursor_label if in_expanded
                                else self.sid_cursor_label)
                target_label.setText(label)
        except (sqlite3.Error, AttributeError, TypeError):
            pass

    def _refresh_sid_plot(self):
        if not hasattr(self, "sid_plot"):
            return
        now = time.time()
        cutoff = now - 86400.0
        try:
            with sqlite3.connect(self.sid_db_path) as db:
                db.execute("DELETE FROM sid_samples WHERE timestamp < ?", (cutoff,))
                db.commit()
                for slot, curve in enumerate(self.sid_curves):
                    freq = float(self.sid_freq_controls[slot].value() * 1000.0)
                    expanded_curve = (self.sid_window_sid_curves[slot]
                                      if getattr(self, "sid_window_sid_curves", None) else None)
                    rows = db.execute(
                        "SELECT timestamp, amplitude_dbfs FROM sid_samples WHERE slot=? AND channel=? AND frequency_hz=? AND timestamp>=? ORDER BY timestamp",
                        (slot, self.channel.currentIndex(), freq, cutoff)).fetchall()
                    if rows:
                        if self.sid_display_mode == "SMOOTH":
                            xdata, ydata = smooth_sid_samples(rows, self.sid_smoothing_minutes)
                        else:
                            xdata, ydata = [r[0] for r in rows], [r[1] for r in rows]
                        curve.setData(xdata, ydata, name=f"SID {slot+1} — {freq/1000:.3f} kHz")
                    else:
                        xdata, ydata = [], []
                        curve.setData([], [], name=f"SID {slot+1} — {freq/1000:.3f} kHz")
                    if expanded_curve is not None:
                        expanded_curve.setData(xdata, ydata,
                                               name=f"SID {slot+1} — {freq/1000:.3f} kHz")
            self.sid_plot.setXRange(cutoff, now, padding=0)
            if self.sid_display_mode == "SMOOTH":
                visible_values = []
                for curve in self.sid_curves:
                    data = curve.getData()
                    if data is not None and len(data) > 1 and data[1] is not None:
                        visible_values.extend([float(v) for v in data[1] if np.isfinite(v)])
                if visible_values:
                    low, high = min(visible_values), max(visible_values)
                    span = max(12.0, high - low)
                    padding = max(3.0, span * 0.20)
                    y_min, y_max = low - padding, high + padding
                    self.sid_plot.setYRange(y_min, y_max, padding=0)
                else:
                    self.sid_plot.setYRange(-120, -60, padding=0)
            else:
                self.sid_plot.setYRange(-160, 0, padding=0)
            if getattr(self, "sid_window_sid_plot", None) is not None:
                self.sid_window_sid_plot.setXRange(cutoff, now, padding=0)
                if self.sid_display_mode == "SMOOTH":
                    self.sid_window_sid_plot.setYRange(
                        *self.sid_plot.getPlotItem().vb.viewRange()[1], padding=0)
                else:
                    self.sid_window_sid_plot.setYRange(-160, 0, padding=0)
        except sqlite3.Error as e:
            self.sid_status.setText(f"SID: database error: {e}")

    def _combo(self, items, current):
        c = QtWidgets.QComboBox()
        c.addItems(items)
        c.setCurrentText(current)
        return c

    def _spin(self, layout, label, widget):
        layout.addWidget(QtWidgets.QLabel(label))
        layout.addWidget(widget)

    def _double(self, value, lo, hi, step, decimals=1):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setValue(value)
        s.setSingleStep(step)
        s.setDecimals(decimals)
        s.setMaximumWidth(105)
        return s

    def _build_ui(self):
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        v = QtWidgets.QVBoxLayout(root)

        title = QtWidgets.QLabel("VLFSCOPE — VLF RECEIVER & SPECTRUM ANALYZER 2.3.25")
        title.setStyleSheet("font-size:20px;font-weight:bold;padding:5px")
        v.addWidget(title)

        bar = QtWidgets.QHBoxLayout()
        self.rate = self._combo(["48000", "96000", "192000"], "96000")
        self.fft = self._combo(["4096", "8192", "16384", "32768", "65536", "131072"], "16384")
        self.window_kind = self._combo(["Hann", "Hamming", "Blackman-Harris", "Flat-top"], "Hann")
        self.channel = self._combo(["CH1", "CH2", "CH3", "CH4"], "CH1")
        self._spin(bar, "Fs", self.rate)
        self._spin(bar, "FFT", self.fft)
        self._spin(bar, "FFT window", self.window_kind)
        self._spin(bar, "Waterfall channel", self.channel)
        v.addLayout(bar)

        buttons = QtWidgets.QHBoxLayout()
        self.start_btn = QtWidgets.QPushButton("START")
        self.stop_btn = QtWidgets.QPushButton("STOP")
        self.rec_btn = QtWidgets.QPushButton("REC 4CH")
        self.rec_stop_btn = QtWidgets.QPushButton("STOP REC")
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.rec_btn.clicked.connect(self.start_record)
        self.rec_stop_btn.clicked.connect(self.stop_record)
        for w in (self.start_btn, self.stop_btn, self.rec_btn, self.rec_stop_btn):
            buttons.addWidget(w)
        self.status = QtWidgets.QLabel("STOPPED")
        buttons.addWidget(self.status, 1)
        v.addLayout(buttons)

        spectrum_header = QtWidgets.QHBoxLayout()
        spectrum_header.addWidget(QtWidgets.QLabel("LIVE SPECTRUM"))
        spectrum_header.addStretch(1)
        self.spectrum_expand_button = QtWidgets.QPushButton("Expand Spectrum")
        self.spectrum_expand_button.clicked.connect(self._open_spectrum_window)
        spectrum_header.addWidget(self.spectrum_expand_button)
        v.addLayout(spectrum_header)

        self.plot = pg.PlotWidget(title="SPECTRUM — 0–48 kHz")
        self.plot.setLabel("bottom", "Frequency", units="Hz")
        self.plot.setLabel("left", "Amplitude", units="dBFS")
        self.plot.setYRange(-120, 0)
        self.plot.showGrid(x=True, y=True, alpha=.3)
        self.plot.addLegend()
        self.curves = [self.plot.plot(pen=pg.intColor(i, hues=4), name=f"CH{i+1}") for i in range(CHANNELS)]
        self.cursor_line = pg.InfiniteLine(angle=90, movable=False,
                                           pen=pg.mkPen("w", width=1, style=QtCore.Qt.DashLine))
        self.plot.addItem(self.cursor_line, ignoreBounds=True)
        self.cursor_line.hide()
        self.plot.scene().sigMouseMoved.connect(self._spectrum_mouse_moved)
        v.addWidget(self.plot, 3)
        self.wplot_zoom = pg.PlotWidget(title="ZOOM WATERFALL — synchronized with the upper spectrum zoom")
        self.wplot_zoom.setLabel("bottom", "Frequency", units="Hz")
        self.wplot_zoom.setLabel("left", "Time", units="cadre")
        self.img_zoom = pg.ImageItem()
        self.img_zoom.setLookupTable(pg.colormap.get("plasma").getLookupTable())
        self.wplot_zoom.addItem(self.img_zoom)
        self.zoom_cursor_line = pg.InfiniteLine(angle=90, movable=False,
            pen=pg.mkPen("w", width=1, style=QtCore.Qt.DashLine))
        self.wplot_zoom.addItem(self.zoom_cursor_line, ignoreBounds=True)
        self.zoom_cursor_line.hide()
        v.addWidget(self.wplot_zoom, 2)
        self.cursor_readout = QtWidgets.QLabel(
            "Spectrum cursor: move the mouse over the plot to read level and SNR"
        )
        self.cursor_readout.setWordWrap(False)
        self.cursor_readout.setFixedHeight(24)
        self.cursor_readout.setSizePolicy(QtWidgets.QSizePolicy.Ignored,
                                          QtWidgets.QSizePolicy.Fixed)

        spectrum_zoom = QtWidgets.QHBoxLayout()
        self.spectrum_fc = self._double(24000, 0, 48000, 500, 0)
        self.spectrum_span = self._double(48, 0.1, 48, 1, 1)
        self.spectrum_reset = QtWidgets.QPushButton("Reset 0–48 kHz")
        self._spin(spectrum_zoom, "Spectrum center Fc (Hz)", self.spectrum_fc)
        self._spin(spectrum_zoom, "Total span (kHz)", self.spectrum_span)
        spectrum_zoom.addWidget(self.spectrum_reset)
        spectrum_zoom.addStretch(1)
        v.addLayout(spectrum_zoom)
        v.addWidget(self.cursor_readout)

        # SID recorder replaces the panoramic waterfall: three configurable
        # frequency channels, sampled every 10 seconds and retained for 24 h.
        sid_controls = QtWidgets.QHBoxLayout()
        self.sid_freq_controls = []
        for i, initial in enumerate(self.sid_frequencies_hz):
            spin = self._double(initial / 1000.0, 0.1, 48.0, 0.1, 3)
            spin.setSuffix(" kHz")
            spin.setMaximumWidth(145)
            self.sid_freq_controls.append(spin)
            self._spin(sid_controls, f"SID frequency {i+1}", spin)
            spin.valueChanged.connect(self._sid_frequency_changed)
        self.sid_status = QtWidgets.QLabel("SID: sample every 10 seconds; display the last 24 hours")
        sid_controls.addWidget(self.sid_status, 1)
        sid_controls.addWidget(QtWidgets.QLabel("SID view"))
        self.sid_mode_combo = self._combo(["RAW", "SMOOTH"], "RAW")
        self.sid_mode_combo.setToolTip("RAW shows stored samples; SMOOTH aggregates samples for display only.")
        sid_controls.addWidget(self.sid_mode_combo)
        sid_controls.addWidget(QtWidgets.QLabel("Smoothing"))
        self.sid_smooth_combo = self._combo(["1 min", "5 min", "10 min", "30 min"], "5 min")
        self.sid_smooth_combo.setToolTip("Time-bin width used only in SMOOTH display mode.")
        sid_controls.addWidget(self.sid_smooth_combo)
        self.sid_mode_combo.currentTextChanged.connect(self._sid_display_mode_changed)
        self.sid_smooth_combo.currentTextChanged.connect(self._sid_smoothing_changed)
        self.sid_visibility = []
        for i, label in enumerate(("SID 1", "SID 2", "SID 3")):
            toggle = QtWidgets.QCheckBox(label)
            toggle.setChecked(True)
            toggle.toggled.connect(lambda checked, index=i: self._set_sid_visibility(index, checked))
            self.sid_visibility.append(toggle)
            sid_controls.addWidget(toggle)
        self.sid_expand_button = QtWidgets.QPushButton("Expand SID")
        self.sid_expand_button.clicked.connect(self._open_sid_window)
        sid_controls.addWidget(self.sid_expand_button)
        v.addLayout(sid_controls)
        self.sid_plot = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem(orientation="bottom")},
                                      title="SID RECORDER — last 24 hours")
        self.sid_plot.setLabel("bottom", "Ora")
        self.sid_plot.setLabel("left", "Amplitude", units="dBFS")
        self.sid_plot.showGrid(x=True, y=True, alpha=.3)
        self.sid_plot.addLegend()
        self.sid_pens = [pg.mkPen(color, width=1.8) for color in ("#ff5252", "#35d05b", "#438cff")]
        self.sid_curves = [self.sid_plot.plot(pen=self.sid_pens[i],
                            connect="finite", name=f"SID {i+1}") for i in range(3)]
        self.sid_plot.setYRange(-160, 0)
        self.sid_plot.setXRange(time.time() - 86400.0, time.time(), padding=0)
        self.sid_plot.getPlotItem().setClipToView(True)
        self.sid_plot.getPlotItem().setDownsampling(auto=True, mode="peak")
        self.sid_cursor_label = QtWidgets.QLabel("Cursor: move over the SID graph to inspect time and amplitude")
        v.addWidget(self.sid_cursor_label)
        self.sid_plot.scene().sigMouseMoved.connect(self._sid_cursor_moved)
        v.addWidget(self.sid_plot, 2)

        controls = QtWidgets.QGridLayout()
        self.top_mode = self._combo(["Auto", "Manual"], "Auto")
        self.zoom_mode = self._combo(["Auto", "Manual"], "Manual")
        self.top_floor = self._double(-110, -160, -10, 1)
        self.top_ceil = self._double(-20, -120, 0, 1)
        self.zoom_floor = self._double(-110, -160, -10, 1)
        self.zoom_ceil = self._double(-20, -120, 0, 1)
        self.avg = self._double(1.0, 1.0, 20.0, 1.0, 0)
        self.low = self._double(100, 50, 47950, 10)
        self.high = self._double(3000, 50, 47950, 100)
        self.carrier = self._double(10000, 0, 47999, 100)
        self.audio_cut = self._double(3000, 100, 15000, 100)
        self.filter_kind = self._combo(["Off", "Low-pass", "High-pass", "Band-pass", "Notch"], "Off")
        self.demod_mode = self._combo(["Off", "AM", "USB", "LSB", "CW"], "Off")
        self.mains_filter = QtWidgets.QCheckBox("ON")
        self.mains_filter.setChecked(False)
        self.mains_filter.setToolTip("Attenuates 50, 100, 150, 200 and 250 Hz during live analysis; WAV recordings remain unfiltered.")

        fields = [
            ("Zoom waterfall contrast", self.zoom_mode),
            ("Zoom WF min dB", self.zoom_floor), ("Zoom WF max dB", self.zoom_ceil),
            ("FFT averaging (1–20)", self.avg), ("Filter", self.filter_kind),
            ("Filter low (Hz)", self.low), ("Filter high (Hz)", self.high),
            ("Carrier (Hz)", self.carrier), ("Audio low-pass (Hz)", self.audio_cut),
            ("Demodulation", self.demod_mode), ("Mains notch filter 50/100/150/200/250 Hz", self.mains_filter)
        ]
        for i, (label, widget) in enumerate(fields):
            r, c = divmod(i, 5)
            controls.addWidget(QtWidgets.QLabel(label), r*2, c)
            controls.addWidget(widget, r*2+1, c)
        v.addLayout(controls)

        self.metrics = QtWidgets.QLabel("Levels: —")
        self.demod_status = QtWidgets.QLabel("Demodulation: off")
        self.zoom_cursor_readout = QtWidgets.QLabel("Zoom waterfall cursor: move the mouse over the plot")
        self.zoom_cursor_readout.setWordWrap(False)
        v.addWidget(self.zoom_cursor_readout)
        v.addWidget(self.metrics)
        v.addWidget(self.demod_status)

        self.rate.currentTextChanged.connect(self._settings_changed)
        self.fft.currentTextChanged.connect(self._settings_changed)
        self.window_kind.currentTextChanged.connect(self._window_changed)
        self.avg.valueChanged.connect(lambda _: setattr(self, "avg_db", None))
        self.spectrum_fc.valueChanged.connect(self._update_spectrum_range)
        self.spectrum_span.valueChanged.connect(self._update_spectrum_range)
        self.spectrum_fc.valueChanged.connect(self._sync_spectrum_window_range)
        self.spectrum_span.valueChanged.connect(self._sync_spectrum_window_range)
        self.spectrum_fc.valueChanged.connect(self._update_zoom_range)
        self.spectrum_span.valueChanged.connect(self._update_zoom_range)
        self.spectrum_reset.clicked.connect(self._reset_spectrum_range)
        self.wplot_zoom.scene().sigMouseMoved.connect(self._zoom_mouse_moved)

    def _open_spectrum_window(self):
        """Open a separate live spectrum view with independent mouse zoom/pan."""
        window = getattr(self, "spectrum_window", None)
        if window is not None and window.isVisible():
            window.raise_()
            window.activateWindow()
            return

        self.spectrum_window = QtWidgets.QMainWindow(self)
        self.spectrum_window.setWindowTitle("VLFscope — Expanded Spectrum")
        self.spectrum_window.resize(1250, 760)
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        self.spectrum_window_readout = QtWidgets.QLabel(
            "Cursor: move over the spectrum to inspect frequency, level and SNR")
        layout.addWidget(self.spectrum_window_readout)
        plot = pg.PlotWidget(title="LIVE SPECTRUM — expanded view")
        plot.setLabel("bottom", "Frequency", units="Hz")
        plot.setLabel("left", "Amplitude", units="dBFS")
        plot.setYRange(-120, 0)
        plot.showGrid(x=True, y=True, alpha=.3)
        plot.addLegend()
        self.spectrum_window_plot = plot
        self.spectrum_window_curves = [
            plot.plot(pen=pg.intColor(i, hues=4), name=f"CH{i+1}")
            for i in range(CHANNELS)
        ]
        # Mirror the station reference markers from the main spectrum.
        self.spectrum_window_marker_items = []
        self._build_expanded_station_markers()
        plot.getPlotItem().vb.sigRangeChanged.connect(self._update_expanded_marker_visibility)
        self.spectrum_window_cursor_line = pg.InfiniteLine(
            angle=90, movable=False,
            pen=pg.mkPen("w", width=1, style=QtCore.Qt.DashLine))
        plot.addItem(self.spectrum_window_cursor_line, ignoreBounds=True)
        self.spectrum_window_cursor_line.hide()
        plot.scene().sigMouseMoved.connect(self._spectrum_window_mouse_moved)
        layout.addWidget(plot, 1)
        self.spectrum_window.setCentralWidget(panel)
        self._copy_spectrum_to_expanded()
        self._sync_spectrum_window_range()
        self.spectrum_window.show()

    def _build_expanded_station_markers(self):
        """Create the same station reference markers in the expanded spectrum."""
        plot = getattr(self, "spectrum_window_plot", None)
        if plot is None:
            return
        for item in getattr(self, "spectrum_window_marker_items", []):
            plot.removeItem(item)
        self.spectrum_window_marker_items = []
        maxf = min(48000.0, self.rate_value / 2.0)
        label_rows = [-8, -17, -26, -35]
        visible = [st for st in self.station_db.stations
                   if 8000.0 <= float(st.frequency_hz) <= maxf]
        for i, st in enumerate(visible):
            f = float(st.frequency_hz)
            line = pg.InfiniteLine(
                pos=f, angle=90, movable=False,
                pen=pg.mkPen((255, 230, 90, 190), width=1, style=QtCore.Qt.DotLine)
            )
            label = pg.TextItem(
                f"{st.callsign} {f/1000:.2f}",
                color=(255, 245, 170), anchor=(0.5, 0.0),
                fill=pg.mkBrush(20, 20, 24, 210),
                border=pg.mkPen(255, 230, 90, 100)
            )
            label.setFont(QtGui.QFont("Sans Serif", 8))
            label.setPos(f, label_rows[i % len(label_rows)])
            plot.addItem(line, ignoreBounds=True)
            plot.addItem(label, ignoreBounds=True)
            self.spectrum_window_marker_items.extend([line, label])
        self._update_expanded_marker_visibility()

    def _update_expanded_marker_visibility(self, *_):
        """Show only station markers inside the expanded plot's visible range."""
        plot = getattr(self, "spectrum_window_plot", None)
        items = getattr(self, "spectrum_window_marker_items", None)
        if plot is None or items is None:
            return
        x_range = plot.getPlotItem().vb.viewRange()[0]
        low, high = x_range
        for i in range(0, len(items), 2):
            line, label = items[i:i+2]
            visible = low <= float(line.value()) <= high
            line.setVisible(visible)
            label.setVisible(visible)

    def _copy_spectrum_to_expanded(self):
        """Copy the latest FFT curves to the expanded spectrum window."""
        curves = getattr(self, "spectrum_window_curves", None)
        if curves is None or self.last_freq is None or self.last_db is None:
            return
        for ch, curve in enumerate(curves):
            curve.setData(self.last_freq, self.last_db[:, ch])

    def _sync_spectrum_window_range(self):
        expanded = getattr(self, "spectrum_window_plot", None)
        if expanded is None:
            return
        x_range = self.plot.getPlotItem().vb.viewRange()[0]
        expanded.getPlotItem().vb.setXRange(x_range[0], x_range[1], padding=0)
        self._update_expanded_marker_visibility()

    def _spectrum_window_mouse_moved(self, pos):
        plot = getattr(self, "spectrum_window_plot", None)
        if plot is None or not plot.sceneBoundingRect().contains(pos):
            if hasattr(self, "spectrum_window_cursor_line"):
                self.spectrum_window_cursor_line.hide()
            return
        point = plot.getPlotItem().vb.mapSceneToView(pos)
        frequency = float(point.x())
        maxf = min(48000.0, self.rate_value / 2.0)
        if self.last_freq is None or self.last_db is None or not 0 <= frequency <= maxf:
            return
        self.spectrum_window_cursor_line.setPos(frequency)
        self.spectrum_window_cursor_line.show()
        ch = self.channel.currentIndex()
        idx = int(np.argmin(np.abs(self.last_freq - frequency)))
        actual_hz = float(self.last_freq[idx])
        level = float(self.last_db[idx, ch])
        noise, snr = estimate_noise_and_snr(self.last_freq, self.last_db[:, ch], actual_hz, 100.0)
        self.spectrum_window_readout.setText(
            f"CH{ch+1} | {actual_hz:.2f} Hz | {level:.1f} dBFS | "
            f"Noise: {noise:.1f} dBFS | Estimated SNR (100 Hz): {snr:.1f} dB")

    def _reset_spectrum_range(self):
        maxf = min(48000.0, self.rate_value / 2.0)
        self.spectrum_fc.blockSignals(True)
        self.spectrum_span.blockSignals(True)
        self.spectrum_fc.setRange(0, maxf)
        self.spectrum_fc.setValue(maxf / 2.0)
        self.spectrum_span.setRange(0.1, maxf / 1000.0)
        self.spectrum_span.setValue(maxf / 1000.0)
        self.spectrum_fc.blockSignals(False)
        self.spectrum_span.blockSignals(False)
        self._update_spectrum_range()
        self._sync_spectrum_window_range()
        self._update_zoom_range()

    def _update_spectrum_range(self, *_):
        maxf = min(48000.0, self.rate_value / 2.0)
        center = min(max(0.0, self.spectrum_fc.value()), maxf)
        span_total = min(self.spectrum_span.value() * 1000.0, maxf)
        half = span_total / 2.0
        low = max(0.0, center - half)
        high = min(maxf, center + half)
        if high - low < span_total:
            if low <= 0.0:
                high = min(maxf, span_total)
            elif high >= maxf:
                low = max(0.0, maxf - span_total)
        if high <= low:
            high = min(maxf, low + 1.0)
        vb = self.plot.getPlotItem().getViewBox()
        vb.setLimits(xMin=0.0, xMax=maxf)
        vb.setXRange(low, high, padding=0, update=True)
        self.plot.setTitle(f"SPECTRUM — {low/1000:.2f}–{high/1000:.2f} kHz")
        for i in range(0, len(self.station_marker_items), 2):
            line, label = self.station_marker_items[i:i+2]
            f = float(line.value())
            visible = low <= f <= high
            line.setVisible(visible)
            label.setVisible(visible)

    def _build_station_markers(self):
        """Show CSV station references on the upper spectrum plot."""
        for item in self.station_marker_items:
            self.plot.removeItem(item)
        self.station_marker_items.clear()
        maxf = min(48000.0, self.rate_value / 2.0)
        # Place labels near the top of the spectrum; stagger them vertically
        # so nearby stations remain readable. Spectrum Y range is -120..0 dBFS.
        label_rows = [-8, -17, -26, -35]
        visible = [st for st in self.station_db.stations
                   if 8000.0 <= float(st.frequency_hz) <= maxf]
        for i, st in enumerate(visible):
            f = float(st.frequency_hz)
            line = pg.InfiniteLine(
                pos=f, angle=90, movable=False,
                pen=pg.mkPen((255, 230, 90, 190), width=1, style=QtCore.Qt.DotLine)
            )
            label = pg.TextItem(
                f"{st.callsign} {f/1000:.2f}",
                color=(255, 245, 170),
                anchor=(0.5, 0.0),
                fill=pg.mkBrush(20, 20, 24, 210),
                border=pg.mkPen(255, 230, 90, 100)
            )
            label.setFont(QtGui.QFont("Sans Serif", 8))
            label.setPos(f, label_rows[i % len(label_rows)])
            self.plot.addItem(line, ignoreBounds=True)
            self.plot.addItem(label, ignoreBounds=True)
            self.station_marker_items.extend([line, label])
        self._update_spectrum_range()

    def _update_zoom_range(self, *_):
        """Apply Fc and total Span (not ± Span) to the zoom waterfall axis."""
        maxf = min(48000.0, self.rate_value / 2.0)
        center = min(max(0.0, self.spectrum_fc.value()), maxf)
        span_total = min(self.spectrum_span.value() * 1000.0, maxf)
        half_span = span_total / 2.0
        low = max(0.0, center - half_span)
        high = min(maxf, center + half_span)
        # Keep the requested total width where possible, while remaining inside
        # the available 0..Nyquist spectrum at the band edges.
        if high - low < span_total:
            if low <= 0.0:
                high = min(maxf, span_total)
            elif high >= maxf:
                low = max(0.0, maxf - span_total)
        if high <= low:
            high = min(maxf, low + 1.0)
        vb = self.wplot_zoom.getPlotItem().getViewBox()
        vb.setLimits(xMin=0.0, xMax=maxf)
        vb.setXRange(low, high, padding=0, update=True)
        self.wplot_zoom.setLabel(
            "bottom", f"Frequency (Fc={center:.0f} Hz, total span={span_total/1000.0:.1f} kHz)"
        )

    def _zoom_mouse_moved(self, pos):
        if not self.wplot_zoom.sceneBoundingRect().contains(pos):
            self.zoom_cursor_line.hide()
            return
        point = self.wplot_zoom.getPlotItem().vb.mapSceneToView(pos)
        frequency = float(point.x())
        if self.last_freq is None or self.last_db is None or frequency < 0 or frequency > min(48000, self.rate_value/2):
            return
        ch = self.channel.currentIndex()
        idx = int(np.argmin(np.abs(self.last_freq - frequency)))
        actual_hz = float(self.last_freq[idx])
        self.zoom_cursor_line.setPos(actual_hz)
        self.zoom_cursor_line.show()
        level_dbfs = float(self.last_db[idx, ch])
        noise_dbfs, snr_db = estimate_noise_and_snr(self.last_freq, self.last_db[:, ch], actual_hz, 100.0)
        self.zoom_cursor_readout.setText(
            f"Zoom cursor CH{ch+1}: {actual_hz:.2f} Hz | Level: {level_dbfs:.1f} dBFS | "
            + (f"Noise: {noise_dbfs:.1f} dBFS | Estimated SNR (100 Hz): {snr_db:.1f} dB"
               if np.isfinite(noise_dbfs) and np.isfinite(snr_db) else "SNR unavailable at this frequency")
        )

    def _spectrum_mouse_moved(self, pos):
        if not self.plot.sceneBoundingRect().contains(pos):
            self.cursor_line.hide()
            return
        point = self.plot.getPlotItem().vb.mapSceneToView(pos)
        frequency = float(point.x())
        maxf = min(48000.0, self.rate_value / 2.0)
        if frequency < 0 or frequency > maxf or self.last_freq is None or self.last_db is None:
            return
        self.cursor_frequency = frequency
        self.cursor_line.setPos(frequency)
        self.cursor_line.show()
        self._update_cursor_readout()

    def _update_cursor_readout(self):
        if self.cursor_frequency is None or self.last_freq is None or self.last_db is None:
            return
        ch = self.channel.currentIndex()
        idx = int(np.argmin(np.abs(self.last_freq - self.cursor_frequency)))
        actual_hz = float(self.last_freq[idx])
        level_dbfs = float(self.last_db[idx, ch])
        bandwidth_hz = 100.0
        noise_dbfs, snr_db = estimate_noise_and_snr(
            self.last_freq, self.last_db[:, ch], actual_hz, bandwidth_hz
        )
        if np.isfinite(noise_dbfs) and np.isfinite(snr_db):
            self.cursor_readout.setText(
                f"Cursor CH{ch+1}: {actual_hz:.2f} Hz | Bin level: {level_dbfs:.1f} dBFS "
                f"| Noise: {noise_dbfs:.1f} dBFS | SNR estimat ({bandwidth_hz:.0f} Hz): {snr_db:.1f} dB"
            )
        else:
            self.cursor_readout.setText(
                f"Cursor CH{ch+1}: {actual_hz:.2f} Hz | Bin level: {level_dbfs:.1f} dBFS "
                "| SNR unavailable at this frequency"
            )

    def callback(self, indata, frames, timing, status):
        try:
            self.q.put_nowait(indata.copy())
        except queue.Full:
            try:
                self.q.get_nowait()
                self.q.put_nowait(indata.copy())
            except queue.Empty:
                pass

    def _clear_buffers(self):
        self.buf = np.zeros((self.fft_size, CHANNELS), np.float32)
        self.collected = 0
        self.wf_top = np.full((WATERFALL_ROWS, self.fft_size//2+1), -120., np.float32)
        self.wf_zoom = np.full_like(self.wf_top, -120.)
        self.avg_db = None

    def _window_changed(self, *_):
        # SID samples use last_db, so the selected window applies to new samples.
        self.avg_db = None

    def _settings_changed(self, *_):
        was_running = self.running
        if was_running:
            self.stop()
        self.rate_value = int(self.rate.currentText())
        self.fft_size = int(self.fft.currentText())
        self._clear_buffers()
        maxf = min(48000.0, self.rate_value / 2.0)
        self.spectrum_fc.setRange(0, maxf)
        self.spectrum_span.setRange(0.1, maxf / 1000.0)
        self._build_station_markers()
        if getattr(self, "spectrum_window_plot", None) is not None:
            self._build_expanded_station_markers()
        self._update_zoom_range()
        if was_running:
            self.start()

    def start(self):
        if self.running:
            return
        self.rate_value = int(self.rate.currentText())
        self.fft_size = int(self.fft.currentText())
        self._clear_buffers()
        while not self.q.empty():
            try: self.q.get_nowait()
            except queue.Empty: break
        try:
            sd.check_input_settings(device=DEVICE, channels=CHANNELS,
                                    samplerate=self.rate_value, dtype="float32")
            self.stream = sd.InputStream(device=DEVICE, channels=CHANNELS,
                samplerate=self.rate_value, blocksize=BLOCKSIZE,
                dtype="float32", callback=self.callback)
            self.stream.start()
            self.running = True
            self.status.setText(f"RECEIVING — {self.rate_value} Hz")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Audio error", str(e))

    def stop(self):
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        self.running = False
        self.status.setText("STOPPED")

    def start_record(self):
        if not self.running:
            QtWidgets.QMessageBox.warning(self, "Recorder", "Start reception before recording.")
            return
        try:
            path = self.recorder.start(self.rate_value)
            self.recording = True
            self.status.setText("RECORDING: " + path)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Recorder", str(e))

    def stop_record(self):
        path = self.recorder.stop()
        self.recording = False
        if path:
            self.status.setText("Saved: " + path)

    def _push_row(self, matrix, row):
        # Retained legacy waterfall row helper.
        matrix[:-1] = matrix[1:].copy()
        matrix[-1] = row

    def _push_zoom_row(self, row):
        # Row 0 is newest. The matrix is transposed for display:
        # frequency is X, time is Y. New rows appear at the bottom.
        self.wf_zoom[1:] = self.wf_zoom[:-1].copy()
        self.wf_zoom[0] = row

    def _levels(self, data, mode, manual_min, manual_max):
        if mode == "Auto":
            lo = float(np.percentile(data, 10))
            hi = float(np.percentile(data, 99))
            lo = max(-150, lo)
            hi = min(0, max(lo + 8, hi))
            return lo, hi
        lo, hi = manual_min.value(), manual_max.value()
        if hi <= lo:
            hi = lo + 1
        return lo, hi

    def update_view(self):
        if not self.running:
            return
        got = False
        while True:
            try:
                block = self.q.get_nowait()
            except queue.Empty:
                break
            got = True
            if self.recording:
                self.recorder.write(block)
            n = len(block)
            if n >= self.fft_size:
                self.buf[:] = block[-self.fft_size:]
                self.collected = self.fft_size
            else:
                self.buf[:-n] = self.buf[n:]
                self.buf[-n:] = block
                self.collected = min(self.fft_size, self.collected + n)
        if not got or self.collected < self.fft_size:
            return

        display_buf = self.buf.copy()
        kind = self.filter_kind.currentText()
        if kind != "Off":
            try:
                filt = DigitalFilter()
                filt.configure(kind, self.low.value(), self.high.value(), self.rate_value)
                for ch in range(CHANNELS):
                    display_buf[:, ch] = signal.sosfilt(filt.sos, display_buf[:, ch])
            except Exception:
                pass

        # Comb notch is applied to live analysis/demodulation only. Recorder writes raw blocks above.
        if self.mains_filter.isChecked():
            try:
                from dsp import apply_mains_notches
                display_buf = apply_mains_notches(display_buf, self.rate_value)
            except Exception as e:
                self.status.setText(f"Mains filter error: {e}")

        freq, db = spectrum_db(display_buf, self.fft_size, self.rate_value, self.window_kind.currentText())
        if self.avg_db is None or self.avg_db.shape != db.shape:
            self.avg_db = db.copy()
        else:
            alpha = 2.0 / (self.avg.value() + 1.0)
            self.avg_db = alpha * db + (1.0 - alpha) * self.avg_db
        db = self.avg_db
        self.last_freq = freq.copy()
        self.last_db = db.copy()

        for ch in range(CHANNELS):
            self.curves[ch].setData(freq, db[:, ch])
        self._copy_spectrum_to_expanded()
        maxf = min(48000, self.rate_value / 2)
        self._update_spectrum_range()

        ch = self.channel.currentIndex()
        self._update_cursor_readout()
        row = db[:, ch]
        self._push_zoom_row(row)

        zoom_levels = self._levels(self.wf_zoom, self.zoom_mode.currentText(),
                                   self.zoom_floor, self.zoom_ceil)
        self.img_zoom.setImage(self.wf_zoom.T, autoLevels=False, levels=zoom_levels)

        self.img_zoom.setRect(QtCore.QRectF(0, 0, maxf, WATERFALL_ROWS))
        self._update_zoom_range()
        self.wplot_zoom.setYRange(0, WATERFALL_ROWS, padding=0)

        rms = np.sqrt(np.mean(self.buf**2, axis=0))
        rms_db = 20*np.log10(np.maximum(rms, 1e-10))
        noise, snr = estimate_noise_and_snr(freq, db[:, ch], self.carrier.value(), 100)
        self.metrics.setText("RMS: " + " | ".join(f"CH{i+1} {rms_db[i]:.1f} dBFS" for i in range(CHANNELS)) +
            f" | Estimated noise: {noise:.1f} dBFS | Estimated SNR: {snr:.1f} dB")

        mode = self.demod_mode.currentText()
        if mode != "Off":
            try:
                self.last_audio = demodulate(display_buf[:, ch], self.rate_value,
                    self.carrier.value(), mode, self.audio_cut.value())
                self.demod_status.setText(f"Demodulation {mode}: experimental processing; audio output is not routed.")
            except Exception as e:
                self.demod_status.setText("Demodulation: " + str(e))
        else:
            self.demod_status.setText("Demodulation: off")

    def closeEvent(self, event):
        self.stop_record()
        self.stop()
        event.accept()


def main():
    app = QtWidgets.QApplication(sys.argv)
    pg.setConfigOptions(antialias=False)
    window = VLFAnalyzer()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
