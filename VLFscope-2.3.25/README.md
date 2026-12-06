# VLFscope

**VLFscope 2.3.25 — English edition**

VLFscope is an experimental audio-band VLF analysis application. It displays an FFT spectrum and synchronized zoom waterfall, supports four-channel WAV recording, and provides a 24-hour SID amplitude recorder for three configurable frequencies.

> VLFscope analyzes audio delivered by an audio interface. It is not an RF receiver and does not control RF hardware gain.

## Features
- Expanded Spectrum view mirrors the main graph's station markers and labels, including zoom/pan visibility.


- Live spectrum with a separate expanded, resizable spectrum window
- Mouse-wheel zoom and drag-to-pan in the expanded spectrum; frequency range follows the main spectrum controls
- Live spectrum cursor readout with frequency, level, noise and estimated SNR
- Live spectrum and synchronized zoom waterfall
- Selectable FFT windows: Hann, Hamming, Blackman-Harris, and Flat-top
- Four-channel WAV recording
- Three-frequency SID amplitude history, sampled every 10 seconds and retained for 24 hours
- SID traces displayed as clean continuous lines without per-sample markers
- Independent show/hide controls for SID 1, SID 2, and SID 3, synchronized in the main and expanded SID graphs
- Mouse cursor readout showing the nearest recorded SID timestamp and amplitude
- Frequency reference markers loaded from `vlf_stations.csv`
- Experimental digital filtering and demodulation controls; filter edge controls accept 50–47,950 Hz, subject to the selected sample rate

See [`docs/VLFscope_User_Guide_EN.pdf`](docs/VLFscope_User_Guide_EN.pdf) for setup, controls, Behringer UMC404HD device identification, troubleshooting, and limitations. The guide's installation and audio-device instructions remain applicable to this release.

## Requirements

- Python 3
- NumPy, SciPy, SoundDevice, SoundFile, PyQt5, and PyQtGraph
- A supported audio input device; a four-channel interface is needed for four-channel recording (for example, Behringer UMC404HD)

## Install and run

On Debian/Kali, the existing project setup uses:

```bash
sudo apt update
sudo apt install python3-numpy python3-scipy python3-sounddevice python3-soundfile python3-pyqt5 python3-pyqtgraph
```

Extract the archive, open a terminal in the project directory, and run:

```bash
python3 main.py
```

Select a supported sample rate and click **START**. Device numbering varies by computer. In this release, select the PortAudio device index in `config.py`; follow the PDF guide's audio-device section. An in-app device selector is planned for a later version.

## Project files

- `main.py` — application and user interface
- `dsp.py` — FFT windows, spectrum, and DSP helpers
- `recorder.py` — four-channel WAV recording
- `station_database.py` — station CSV loading
- `vlf_stations.csv` — frequency reference data
- `config.py` — audio and display defaults
- `docs/VLFscope_User_Guide_EN.pdf` — separate English user guide

## Limitations

This is experimental software, not a calibrated measurement instrument. Levels and SNR are estimates based on the audio input. Station data are an initial, incomplete reference list and should be independently verified. Experimental demodulation does not route audio to an output in this version. Use the software and recordings in compliance with applicable laws and permissions.

## License

Copyright © 2026 Moldovanu Cristian Carsium.

This project is licensed under the GNU General Public License, version 3.0. See [`LICENSE`](LICENSE) for the complete license text. Third-party components and data may be subject to their own terms; verify their licenses before redistribution.
