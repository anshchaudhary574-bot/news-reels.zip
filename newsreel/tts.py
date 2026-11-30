"""Hindi voiceover. Main: Azure Speech (neural male voice). Backup: Kokoro (free, local)."""
import io
import time
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import requests
import soundfile as sf

from .util import env, log

SR = 24000
KOKORO_FILES = {
    "kokoro-v1.0.onnx": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    "voices-v1.0.bin": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
}
CACHE = Path(env("NEWSREEL_CACHE", str(Path.home() / ".cache" / "newsreel")))


def _trim(a, thr=0.01, pad=0.04):
    idx = np.where(np.abs(a) > thr)[0]
    if len(idx) == 0:
        return a
    s = max(0, idx[0] - int(pad * SR))
    e = min(len(a), idx[-1] + int(pad * SR))
    return a[s:e]


class _RateLimited(Exception):
    def __init__(self, after):
        super().__init__("rate limited")
        self.after = after


class AzureTTS:
    name = "azure"

    def __init__(self, voice, rate):
        self.key = env("AZURE_SPEECH_KEY")
        self.region = env("AZURE_SPEECH_REGION", "centralindia")
        self.voice, self.rate = voice, rate
        self._last = 0.0
        if not self.key:
            raise RuntimeError("AZURE_SPEECH_KEY not set")

    def say(self, text):
        # free F0 tier: ~20 requests/minute -> pace requests and wait on 429
        for attempt in range(6):
            gap = 3.2 - (time.time() - self._last)
            if gap > 0:
                time.sleep(gap)
            self._last = time.time()
            try:
                return self._say(text)
            except _RateLimited as e:
                wait = min(60, e.after or 15 * (attempt + 1))
                log.info("Azure rate limit, waiting %ss", wait)
                time.sleep(wait)
        raise RuntimeError("Azure TTS kept rate-limiting")

    def _say(self, text):
        ssml = (f"<speak version='1.0' xml:lang='hi-IN'><voice name='{self.voice}'>"
                f"<prosody rate='{self.rate}'>{escape(text)}</prosody></voice></speak>")
        r = requests.post(
            f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1",
            data=ssml.encode("utf-8"), timeout=60,
            headers={"Ocp-Apim-Subscription-Key": self.key,
                     "Content-Type": "application/ssml+xml",
                     "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
                     "User-Agent": "newsreel"})
        if r.status_code == 429:
            ra = r.headers.get("Retry-After", "")
            raise _RateLimited(int(ra) if ra.isdigit() else None)
        if r.status_code != 200:
            raise RuntimeError(f"Azure TTS {r.status_code}: {r.text[:200]}")
        a, sr = sf.read(io.BytesIO(r.content), dtype="float32")
        if sr != SR:
            raise RuntimeError(f"unexpected sample rate {sr}")
        return _trim(a)


class KokoroTTS:
    name = "kokoro"

    def __init__(self, voice, speed):
        from kokoro_onnx import Kokoro
        CACHE.mkdir(parents=True, exist_ok=True)
        for fn, url in KOKORO_FILES.items():
            p = CACHE / fn
            if not p.exists():
                log.info("Downloading Kokoro voice file %s", fn)
                with requests.get(url, stream=True, timeout=300) as r:
                    r.raise_for_status()
                    with open(p.with_suffix(".part"), "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                p.with_suffix(".part").rename(p)
        self.k = Kokoro(str(CACHE / "kokoro-v1.0.onnx"), str(CACHE / "voices-v1.0.bin"))
        self.voice, self.speed = voice, speed

    def say(self, text):
        a, sr = self.k.create(text, voice=self.voice, speed=self.speed, lang="hi")
        if sr != SR:
            raise RuntimeError(f"unexpected sample rate {sr}")
        return _trim(np.asarray(a, dtype="float32"))


class Voice:
    """Tries Azure first; if it fails, switches to Kokoro for the rest of the run."""

    def __init__(self, vcfg):
        self.vcfg = vcfg
        self.engine = None
        self.notes = []
        prefer = env("TTS_ENGINE", "azure")
        if prefer == "azure":
            try:
                self.engine = AzureTTS(vcfg.get("azure_voice", "hi-IN-MadhurNeural"), vcfg.get("azure_rate", "+0%"))
            except Exception as e:  # noqa: BLE001
                self.notes.append(f"Azure voice unavailable ({e}); using Kokoro backup")
        if self.engine is None:
            self._to_kokoro()

    def _to_kokoro(self):
        self.engine = KokoroTTS(self.vcfg.get("kokoro_voice", "hm_omega"), self.vcfg.get("kokoro_speed", 1.0))

    def say(self, text):
        try:
            return self.engine.say(text)
        except Exception as e:  # noqa: BLE001
            if self.engine.name == "azure":
                log.warning("Azure TTS failed: %s — switching to Kokoro", e)
                self.notes.append(f"Azure voice failed mid-run ({str(e)[:80]}); switched to Kokoro")
                self._to_kokoro()
                return self.engine.say(text)
            raise
