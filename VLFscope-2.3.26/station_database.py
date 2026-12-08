import csv
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Station:
    frequency_hz: float
    callsign: str
    site: str
    country: str
    region: str
    band: str
    source: str
    status_notes: str
    confidence: str

class StationDatabase:
    """CSV-backed frequency lookup. A frequency match is only a candidate."""
    def __init__(self, csv_path):
        self.path = Path(csv_path)
        self.stations = []
        self.load()

    def load(self):
        self.stations.clear()
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    freq = float(row.get("frequency_hz") or float(row["frequency_khz"]) * 1000)
                except (ValueError, KeyError, TypeError):
                    continue
                notes = row.get("status_notes", "")
                source = row.get("source", "")
                confidence = "documentată ITU" if "ITU-R" in source else "sursă secundară"
                self.stations.append(Station(
                    frequency_hz=freq,
                    callsign=row.get("callsign", ""),
                    site=row.get("site", ""),
                    country=row.get("country", ""),
                    region=row.get("region", ""),
                    band=row.get("band", ""),
                    source=source,
                    status_notes=notes,
                    confidence=confidence
                ))
        self.stations.sort(key=lambda x: x.frequency_hz)

    def match_peaks(self, peaks, tolerance_hz=10.0, region="Toate"):
        results = []
        region_map = {"Toate": None, "Europa": "Europe", "Asia": "Asia", "Africa": "Africa"}
        allowed = region_map.get(region, region)
        for peak_hz, peak_db in peaks:
            candidates = [
                st for st in self.stations
                if (allowed is None or allowed in st.region)
                and abs(st.frequency_hz - peak_hz) <= tolerance_hz
            ]
            for st in candidates:
                results.append((float(peak_hz), float(peak_db), st,
                                float(peak_hz - st.frequency_hz)))
        results.sort(key=lambda x: abs(x[3]))
        return results
