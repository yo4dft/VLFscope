import numpy as np
from scipy import signal

def make_window(name, size):
    """Return an FFT window by UI name."""
    key = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    windows = {
        "hann": signal.windows.hann,
        "hamming": signal.windows.hamming,
        "blackman_harris": signal.windows.blackmanharris,
        "flat_top": signal.windows.flattop,
        "flat_top": signal.windows.flattop,
        "flattop": signal.windows.flattop,
    }
    return windows.get(key, signal.windows.hann)(int(size), sym=False).astype(np.float32)

def spectrum_db(data, fft_size, sample_rate, window_name="Hann"):
    """Return one-sided coherent-gain-corrected amplitude spectrum in dBFS."""
    window = make_window(window_name, fft_size)
    spec = np.fft.rfft(data * window[:, None], axis=0)
    mag = 2.0 * np.abs(spec) / max(np.sum(window), 1e-12)
    db = 20.0 * np.log10(np.maximum(mag, 1e-10))
    freq = np.fft.rfftfreq(fft_size, 1.0 / sample_rate)
    return freq, db

def find_peaks(freq, db, floor_db=-120.0, prominence_db=6.0, max_peaks=12):
    valid = db >= floor_db
    idx, props = signal.find_peaks(db, prominence=prominence_db)
    idx = [i for i in idx if valid[i]]
    idx = sorted(idx, key=lambda i: db[i], reverse=True)[:max_peaks]
    return [(float(freq[i]), float(db[i])) for i in idx]

def estimate_noise_and_snr(freq, db, center_hz, signal_bw_hz=100.0):
    """Simple estimate: signal band power vs median nearby out-of-band noise.
    This is an estimate, not a calibrated RF SNR measurement.
    """
    if len(freq) < 3:
        return float("nan"), float("nan")
    signal_mask = np.abs(freq - center_hz) <= signal_bw_hz / 2
    noise_mask = (np.abs(freq - center_hz) >= signal_bw_hz) & \
                 (np.abs(freq - center_hz) <= signal_bw_hz * 3)
    if not np.any(signal_mask) or not np.any(noise_mask):
        return float("nan"), float("nan")
    sig_power = np.mean(10 ** (db[signal_mask] / 10))
    noise_power = np.mean(10 ** (db[noise_mask] / 10))
    noise_db = 10 * np.log10(max(noise_power, 1e-20))
    snr_db = 10 * np.log10(max(sig_power, 1e-20) / max(noise_power, 1e-20))
    return float(noise_db), float(snr_db)

class DigitalFilter:
    def __init__(self):
        self.sos = None
        self.zi = None
        self.signature = None

    def configure(self, kind, low_hz, high_hz, sample_rate, order=4):
        """Configure a digital filter while keeping its edges below Nyquist.

        The UI permits 50..47950 Hz. At a sample rate below 96 kHz,
        the usable upper edge is automatically limited to Nyquist - 50 Hz.
        """
        nyq = float(sample_rate) / 2.0
        upper_edge = min(47950.0, nyq - 50.0)
        if upper_edge <= 50.0:
            raise ValueError("Sample rate is too low for the requested filter range")

        low_hz = float(low_hz)
        high_hz = float(high_hz)

        if kind == "Off":
            self.sos = None
            self.zi = None
            self.signature = ("Off", sample_rate)
            return
        if kind == "Low-pass":
            wn, btype = min(max(high_hz, 50.0), upper_edge), "lowpass"
        elif kind == "High-pass":
            wn, btype = min(max(low_hz, 50.0), upper_edge), "highpass"
        elif kind == "Band-pass":
            low = max(low_hz, 50.0)
            high = min(high_hz, upper_edge)
            if low >= high:
                raise ValueError("Band-pass LOW must be lower than HIGH")
            wn, btype = [low, high], "bandpass"
        elif kind == "Notch":
            # A narrow notch is represented by a band-stop Butterworth.
            low = max(low_hz, 50.0)
            high = min(high_hz, upper_edge)
            if low >= high:
                raise ValueError("Notch LOW must be lower than HIGH")
            wn, btype = [low, high], "bandstop"
        else:
            raise ValueError("Tip de filtru necunoscut")
        self.sos = signal.butter(order, wn, btype=btype, fs=sample_rate, output="sos")
        self.zi = None
        self.signature = (kind, low_hz, high_hz, sample_rate, order)

    def process(self, x):
        if self.sos is None:
            return x
        if self.zi is None:
            self.zi = signal.sosfilt_zi(self.sos) * x[0]
        y, self.zi = signal.sosfilt(self.sos, x, zi=self.zi)
        return y

def apply_mains_notches(data, sample_rate, q=35.0):
    """Attenuate 50 Hz mains hum and harmonics through 250 Hz.

    Applies zero-phase notch sections to each column. Intended for live display
    and demodulation; callers should keep original samples for recording.
    """
    x = np.asarray(data, dtype=np.float32)
    harmonics = (50.0, 100.0, 150.0, 200.0, 250.0)
    sections = []
    for f0 in harmonics:
        if 0 < f0 < sample_rate / 2:
            b, a = signal.iirnotch(f0, q, fs=sample_rate)
            sections.append(signal.tf2sos(b, a))
    if not sections:
        return x.copy()
    sos = np.vstack(sections)
    if x.ndim == 1:
        return signal.sosfiltfilt(sos, x).astype(np.float32)
    out = np.empty_like(x, dtype=np.float32)
    for ch in range(x.shape[1]):
        out[:, ch] = signal.sosfiltfilt(sos, x[:, ch]).astype(np.float32)
    return out


def demodulate(x, sample_rate, carrier_hz, mode, audio_cutoff=3000.0, bfo_hz=700.0):
    """Experimental block demodulator for real audio-band RF samples.

    AM: envelope detection.
    USB/LSB: analytic-signal downconversion, then select positive/negative
    complex-baseband frequencies respectively.
    CW: beat-frequency oscillator after downconversion.

    Blocks are processed independently; production use should add overlap
    buffering and audio-output routing.
    """
    x = np.asarray(x, dtype=np.float32)
    if mode == "Off":
        return np.zeros_like(x)
    if not (0 <= carrier_hz < sample_rate / 2):
        raise ValueError("Frecvența purtătoare trebuie să fie între 0 și Nyquist.")
    if len(x) < 16:
        return np.zeros_like(x)

    analytic = signal.hilbert(x)
    t = np.arange(len(x), dtype=np.float64) / sample_rate
    mixed = analytic * np.exp(-2j * np.pi * carrier_hz * t)
    cutoff = min(audio_cutoff, sample_rate * 0.45)

    if mode == "AM":
        sos = signal.butter(5, cutoff, btype="lowpass", fs=sample_rate, output="sos")
        baseband = signal.sosfilt(sos, mixed)
        audio = np.abs(baseband)
        audio = audio - np.mean(audio)

    elif mode in ("USB", "LSB"):
        # Select only one side of complex baseband. Positive offsets are USB;
        # negative offsets are LSB. FFT block filtering is experimental.
        spec = np.fft.fft(mixed)
        bins = np.fft.fftfreq(len(mixed), d=1.0 / sample_rate)
        if mode == "USB":
            keep = (bins > 0) & (bins <= cutoff)
        else:
            keep = (bins < 0) & (bins >= -cutoff)
        spec[~keep] = 0
        selected = np.fft.ifft(spec)
        audio = np.real(selected)

    elif mode == "CW":
        sos = signal.butter(5, cutoff, btype="lowpass", fs=sample_rate, output="sos")
        baseband = signal.sosfilt(sos, mixed)
        audio = np.real(baseband * np.exp(2j * np.pi * bfo_hz * t))
    else:
        raise ValueError("Mod demodulare necunoscut")

    peak = np.max(np.abs(audio)) if len(audio) else 0
    if peak > 1e-9:
        audio = 0.8 * audio / peak
    return audio.astype(np.float32)
