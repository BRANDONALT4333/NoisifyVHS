# NoisifyVHS

<img width="384" height="384" alt="9XR2ITAAAABklEQVQDAJOHVAs7ZHAAAAAElFTkSuQmCC" src="https://github.com/user-attachments/assets/6717bba8-acdc-422c-94a1-7176d9708fb2" />

**Finally!** A free and open sourced, period accurate, believable VHS-era tape noise generator! Add wow/flutter, hum, crackle, dropouts, and lo-fi tape character. Add your very own audio, and turn normal audio into VHS audio!

NoisifyVHS is a single-file Python/Tkinter app for generating layered VHS noise beds and applying VHS-style processing to existing audio.

> Windows support is currently in the works. Run it from source on Linux or macOS for now.

## Features

- Layered noise generator: tape hiss, bass rumble, hum, buzz, crackle, servo whine, wow & flutter.
- Extra texture effects: pops/snaps, fry/sizzle, fire crackle.
- VHS-style audio processing: noise under audio, bass/sub boost, tape squash/saturation, bandwidth loss, muffle drift, wow/flutter, stereo narrowing, azimuth drift, dropouts.
- WAV export up to 30 minutes.
- Optional ffmpeg decoding for MP3/FLAC/OGG/M4A input.

## Requirements

- Python 3.10+ recommended
- `numpy`
- `tkinter` included with most Python installs; on Debian/Ubuntu install with:

```bash
sudo apt install python3-tk
```

- Optional: `ffmpeg` for non-WAV input files

## How to run?

Download the zip file, and on your terminal, enter it via cd, run these commands:

`python3 noisifyvhs.py`

## Project layout

```text
noisifyvhs.py                  main app
assets/                        logos and boot animation
LICENSE                        MIT license
requirements.txt               runtime dependency
```
