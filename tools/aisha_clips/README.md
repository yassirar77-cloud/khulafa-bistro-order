# Aisha clip library builder

`static/audio/clips/` (WAV clips + `manifest.json`) is generated from the
original voice recordings in `static/audio/wavs` (0001–0258.wav and
UP_001–112.mp3 rejoined into three continuous streams).

Steps used: transcribe with word timestamps -> forced alignment (`fa.py`,
torchaudio MMS_FA) -> `build2.py` cuts each menu item, number, waiter phrase
and suggestion at the aligned word boundaries and writes the manifest.
The scripts expect the intermediate files (`*.npy`, `fa.json`) in a scratch
directory; paths at the top of each script need adjusting to re-run.

`waiter.py` reads the manifest; nothing here runs in production.
