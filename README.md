# NoisifyVHS

Turn clean audio into believable VHS-era tape noise, wow/flutter, hum, crackle, dropouts, and lo-fi tape character.

NoisifyVHS is a single-file Python/Tkinter app for generating layered VHS noise beds and applying VHS-style processing to existing audio.

> Windows support is currently removed/disabled. Run it from source on Linux or macOS for now.

## Features

- Layered noise generator: tape hiss, bass rumble, hum, buzz, crackle, servo whine, wow & flutter
- Extra texture effects: pops/snaps, fry/sizzle, fire crackle
- VHS-style audio processing: noise under audio, bass/sub boost, tape squash/saturation, bandwidth loss, muffle drift, wow/flutter, stereo narrowing, azimuth drift, dropouts
- Presets for decades/styles: 70s home deck, 80s top-loader, 90s rental tape, dirty VHS, broken/damaged, haunted basement, and more
- WAV export up to 30 minutes
- Optional ffmpeg decoding for MP3/FLAC/OGG/M4A input

## Requirements

- Python 3.10+ recommended
- `numpy`
- `tkinter` included with most Python installs; on Debian/Ubuntu install with:

```bash
sudo apt install python3-tk
```

- Optional: `ffmpeg` for non-WAV input files

## Run from source

```bash
python -m pip install -r requirements.txt
python noisifyvhs.py
```

## Project layout

```text
noisifyvhs.py                  main app
assets/                        logos and boot animation
LICENSE                        MIT license
requirements.txt               runtime dependency
```

## Notes

- WAV files load directly.
- MP3, FLAC, OGG, M4A, and similar formats require ffmpeg.
- On Linux, the boot animation is skipped if `NOISIFYVHS_NO_SPLASH` is set.

## License

MIT. See `LICENSE`.
