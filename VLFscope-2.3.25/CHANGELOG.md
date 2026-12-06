# Changelog

## VLFscope 2.3.25 — Bandpass limits test
- Based on the VLFscope 2.3.24 source archive.
- Extended Filter low and Filter high controls to 50–47,950 Hz.
- Added validation that Band-pass and Notch lower edges remain below their upper edges.
- DSP upper cutoff is constrained to Nyquist minus 50 Hz; at 96 kHz sample rate this permits up to 47,950 Hz.
- No intentional changes to Spectrum, Zoom Waterfall, SID, recording, or expanded graph behavior.

# Changelog

## 2.3.24
- Added the same CSV-based VLF station frequency markers and labels to the expanded Spectrum window.
- Marker visibility follows the expanded window's current frequency range during zoom and pan.
- Expanded-window markers use the same station database, labels, colors, and frequency positions as the main spectrum.


## 2.3.23
- Added an Expand Spectrum button that opens a separate, resizable live spectrum window.
- The expanded spectrum updates from the same live FFT data as the main graph.
- Added cursor readout in the expanded window for frequency, amplitude, estimated noise and SNR.
- Preserved pyqtgraph mouse-wheel zoom and drag-to-pan in the expanded graph; its frequency range follows the main spectrum controls.
- Retained the existing Expand SID window and 10-second SID sampling.

## 2.3.22
- Improved SID graph readability with continuous colored traces and no per-sample markers.
- Added independent show/hide controls for SID 1, SID 2, and SID 3; visibility is synchronized between the main and expanded SID graphs.
- Added a cursor readout for the nearest recorded SID sample, showing timestamp and amplitude in dBFS.
- Preserved 10-second sampling and the rolling 24-hour history.
- Kept the vertical axis in dBFS; no uncalibrated voltage conversion is applied.

## 2.3.21
- Updated the main application heading and window title to VLFscope 2.3.21.
- Changed SID sampling interval from five minutes to 10 seconds.
- Retained the rolling 24-hour SID history and synchronized expanded SID graph.

## 2.3.20
- Added an Expand SID button that opens a separate, resizable window showing only the SID graph.
- The expanded graph shares the same stored samples, selected channel, frequency controls, and 24-hour time range as the main graph.

## 2.3.19 — English edition
- English interface and project documentation.
- Selectable FFT windows: Hann, Hamming, Blackman-Harris, and Flat-top.
- Spectrum and SID measurements use the selected window; historical SID samples are not recalculated.
- Added the VLFscope project name and standalone English PDF user guide for the GitHub release package.
