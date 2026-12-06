import soundfile as sf
from datetime import datetime

class FourChannelRecorder:
    def __init__(self):
        self.writer = None
        self.path = None

    def start(self, sample_rate, folder="."):
        if self.writer is not None:
            raise RuntimeError("Înregistrarea este deja activă.")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = f"{folder}/VLF_4CH_{stamp}.wav"
        self.writer = sf.SoundFile(
            self.path, mode="w", samplerate=sample_rate,
            channels=4, subtype="PCM_24", format="WAV"
        )
        return self.path

    def write(self, block):
        if self.writer is not None:
            self.writer.write(block)

    def stop(self):
        if self.writer is not None:
            self.writer.close()
            self.writer = None
        return self.path
