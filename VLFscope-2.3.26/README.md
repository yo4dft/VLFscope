# VLFscope

**VLFscope 2.3.25 — English edition**

VLFscope is an experimental audio-band VLF spectrum and SID monitoring application. It analyzes audio supplied by a supported sound interface; it is not an RF receiver and does not control RF hardware gain.

## What's included in 2.3.25

This release package is built from the user-confirmed **VLFscope 2.3.25 — Full Source Test** archive. The application logic is retained from that tested source. Only the displayed application version strings and release documentation have been aligned to 2.3.25.

### Main application capabilities
- Live four-channel spectrum display and synchronized zoom waterfall.
- Adjustable spectrum center frequency and total displayed span; zoom waterfall follows the selected spectrum range.
- Separate resizable Expanded Spectrum window, with live updates, cursor readout (frequency, level, estimated noise and SNR), mouse-wheel zoom and drag-to-pan.
- VLF station reference markers and labels loaded from `vlf_stations.csv`; markers are also shown in Expanded Spectrum and follow its visible frequency range.
- Selectable FFT windows: Hann, Hamming, Blackman-Harris and Flat-top.
- FFT averaging control (1–20) for a smoother spectrum display.
- Four-channel WAV recording.
- Three configurable SID frequency channels, sampled every 10 seconds, with a rolling 24-hour history.
- Continuous SID traces, independent show/hide controls, cursor readout, and a separate resizable Expanded SID window.
- Experimental digital filtering: Off, Low-pass, High-pass, Band-pass and Notch. Filter edge controls accept 50–47,950 Hz; the DSP also constrains the upper edge relative to the selected sample rate/Nyquist limit.
- Optional mains-harmonic attenuation at 50, 100, 150, 200 and 250 Hz for live analysis.
- Experimental AM, USB, LSB and CW demodulation controls.

### Changes specifically recorded for 2.3.25
- Extended the Filter low and Filter high controls to the 50–47,950 Hz range.
- Added/retained validation requiring the lower edge to be below the upper edge for Band-pass and Notch filters.
- Constrained the DSP upper cutoff to remain below the Nyquist limit (with a 50 Hz margin).
- Updated the visible application title and heading to identify this package as 2.3.25.

Earlier functionality retained in this release is listed in `CHANGELOG.md`.

## Requirements
- Python 3
- NumPy, SciPy, SoundDevice, SoundFile, PyQt5 and PyQtGraph
- A supported audio input device; a four-channel interface is required for four-channel recording (for example, Behringer UMC404HD)

## Install and run on Debian/Kali
Install the system packages:
```bash
sudo apt update
sudo apt install python3-numpy python3-scipy python3-sounddevice python3-soundfile python3-pyqt5 python3-pyqtgraph
```
Extract the archive, open a terminal in the `VLFscope-2.3.25` directory, and run:
```bash
python3 main.py
```
Select a supported sample rate and click **START**. Audio-device numbering varies between computers. Set the PortAudio device index in `config.py` (`DEVICE = 0` by default). Consult `docs/VLFscope_User_Guide_EN.pdf` for setup, audio-device identification and troubleshooting. An in-app audio-device selector is not included in this release.

## Project files
- `main.py` — application and user interface
- `dsp.py` — FFT, filtering, noise/SNR estimation and demodulation helpers
- `recorder.py` — four-channel WAV recording
- `station_database.py` — station CSV loading
- `vlf_stations.csv` — VLF frequency reference data
- `config.py` — audio and display defaults
- `docs/VLFscope_User_Guide_EN.pdf` — separate English user guide

## Notes and limitations
- This is experimental software, not a calibrated measurement instrument. Levels and SNR are estimates derived from the audio input.
- The station list is an initial reference dataset and may be incomplete or out of date; verify station data independently.
- Demodulation is experimental; this version does not route demodulated audio to an output device.
- WAV recordings are made from the audio input; live-analysis filtering should not be interpreted as changing the recorded source signal.
- The application has been confirmed working by the project author using the Full Source Test build. This packaging step includes static source checks only; it is not an independent live test on every audio interface or Kali installation.

## License and copyright
Copyright © 2026 Moldovanu Cristian Carsium.

The project source code is licensed under the GNU General Public License, version 3. See `LICENSE`. Third-party components and datasets may have separate terms; verify their terms before redistribution.


## SID display modes (2.3.26 test)

The SID recorder keeps its original samples in SQLite. The display can be switched
between **RAW** (stored samples) and **SMOOTH** (display-only aggregation). SMOOTH
offers 1, 5, 10 and 30 minute intervals and adaptive vertical scaling. Switching
display modes does not rewrite or delete the recorded samples.
