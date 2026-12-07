"""Background music generated in code + voice placement + ducking. 48 kHz stereo output."""
import numpy as np

SR = 48000


def _resample(a, sr_in, sr_out=SR):
    if sr_in == sr_out:
        return a
    n = int(len(a) * sr_out / sr_in)
    x = np.linspace(0, len(a) - 1, n)
    return np.interp(x, np.arange(len(a)), a).astype("float32")


def _env(n, a=0.01, r=0.3):
    e = np.ones(n, dtype="float32")
    # clip fades to the segment length: the last music bar can be shorter than the fade
    na = min(int(a * SR), n)
    nr = min(int(r * SR), n)
    if na:
        e[:na] = np.linspace(0, 1, na)
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def make_music(duration, seed=7, bpm=100, style="tech"):
    """Soft electronic bed: pad chords, sub bass, light kick and hats."""
    rng = np.random.default_rng(seed)
    n = int(duration * SR) + SR
    t = np.arange(n) / SR
    out = np.zeros(n, dtype="float32")
    beat = 60 / bpm
    bar = beat * 4
    # A minor: Am F C G  (MIDI roots)
    prog = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)] if style != "finance" else \
           [(50, 53, 57), (46, 50, 53), (53, 57, 60), (48, 52, 55)]
    f = lambda m: 440 * 2 ** ((m - 69) / 12)  # noqa: E731

    # pad
    bars = int(np.ceil(n / SR / bar))
    for b in range(bars):
        s, e = int(b * bar * SR), min(n, int((b + 1) * bar * SR))
        if s >= n:
            break
        seg = t[s:e] - t[s]
        chord = prog[b % len(prog)]
        sig = np.zeros(e - s, dtype="float32")
        for m in chord:
            for det in (-0.08, 0.08):
                fr = f(m) * (1 + det / 100)
                sig += (np.sin(2 * np.pi * fr * seg) + 0.25 * np.sin(4 * np.pi * fr * seg)
                        + 0.1 * np.sin(6 * np.pi * fr * seg)).astype("float32")
        sig *= _env(e - s, a=0.4, r=0.5) * 0.035
        out[s:e] += sig
        # sub bass on beats 1 and 3
        for k in (0, 2):
            bs = s + int(k * beat * SR)
            be = min(n, bs + int(beat * 1.6 * SR))
            if bs >= n:
                continue
            st = t[bs:be] - t[bs]
            out[bs:be] += (np.sin(2 * np.pi * f(chord[0] - 24) * st) * _env(be - bs, 0.01, 0.4) * 0.11).astype("float32")
    # kick
    kn = int(0.25 * SR)
    kt = np.arange(kn) / SR
    kick = (np.sin(2 * np.pi * (50 + 90 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 14) * 0.22).astype("float32")
    # hat
    hn = int(0.05 * SR)
    hat = (rng.standard_normal(hn) * np.exp(-np.arange(hn) / SR * 90) * 0.025).astype("float32")
    hat = hat - np.concatenate([[0], hat[:-1]])  # crude highpass
    nbeats = int(n / SR / beat)
    for k in range(nbeats):
        s = int(k * beat * SR)
        if s + kn < n:
            out[s:s + kn] += kick
        hs = int((k + 0.5) * beat * SR)
        if hs + hn < n:
            out[hs:hs + hn] += hat
    # fade in/out
    out[: SR] *= np.linspace(0, 1, SR)
    out = out[: int(duration * SR)]
    fo = min(len(out), int(1.5 * SR))
    out[-fo:] *= np.linspace(1, 0, fo)
    return out


def whoosh(dur=0.45, seed=1):
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    noise = rng.standard_normal(n).astype("float32")
    sweep = np.linspace(0.02, 0.35, n) ** 1.5
    # rising low-pass sweep (one-pole filter with changing cutoff)
    acc, out = 0.0, np.empty(n, dtype="float32")
    for i in range(n):
        acc += sweep[i] * (noise[i] - acc)
        out[i] = acc
    env = np.sin(np.linspace(0, np.pi, n)) ** 2
    return out * env * 0.12


def _box(x, k):
    """Same result as np.convolve(x, np.ones(k) / k, mode="same"), but instant (running sum)."""
    n = len(x)
    c = np.concatenate([[0.0], np.cumsum(x, dtype="float64")])
    m = np.arange(n) + (k - 1) // 2
    hi = np.minimum(m + 1, n)
    lo = np.clip(m - k + 1, 0, n)
    return ((c[hi] - c[lo]) / k).astype("float32")


def mix(voice_clips, total_dur, transitions, seed=7, style="tech"):
    """voice_clips: list of (start_sec, np.array@24k). Returns stereo float32 @48k."""
    n = int(total_dur * SR)
    voice = np.zeros(n, dtype="float32")
    for start, clip in voice_clips:
        c = _resample(clip, 24000)
        s = int(start * SR)
        e = min(n, s + len(c))
        voice[s:e] += c[: e - s]
    peak = np.max(np.abs(voice)) or 1
    voice *= 0.89 / peak

    music = make_music(total_dur, seed=seed, style=style)[:n]
    # ducking envelope from voice activity
    win = int(0.05 * SR)
    act = _box(np.abs(voice), win) > 0.02
    duck = np.where(act, 0.32, 1.0).astype("float32")
    k = int(0.25 * SR)
    duck = _box(duck, k)
    music *= duck * 0.9

    sfx = np.zeros(n, dtype="float32")
    w = whoosh()
    for tt in transitions:
        s = int(max(0, tt - 0.2) * SR)
        e = min(n, s + len(w))
        sfx[s:e] += w[: e - s]

    mono = voice + music + sfx
    pk = np.max(np.abs(mono)) or 1
    if pk > 0.98:
        mono *= 0.98 / pk
    return np.stack([mono, mono], axis=1)
