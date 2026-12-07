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
- `tkinter` (usually included with Python, though some OSs package it separately)
- Optional: `ffmpeg` for non-WAV input files (MP3, FLAC, OGG, M4A)

### Installing Dependencies by OS

#### Debian / Ubuntu / Linux Mint
```bash
sudo apt update
sudo apt install python3-tk python3-numpy ffmpeg
```

#### Arch Linux / Manjaro / CachyOS
```bash
sudo pacman -S tk python-numpy ffmpeg
```

#### Fedora
```bash
sudo dnf install python3-tkinter python3-numpy ffmpeg
```

#### openSUSE
```bash
sudo zypper install python3-tk python3-numpy ffmpeg
```

#### macOS (via Homebrew)
```bash
brew install python-tk ffmpeg
pip3 install numpy
```

*(Note: Omit `ffmpeg` from the commands above if you only plan to work with `.wav` files.)*

## How to run?

1. Download and extract the zip file (or clone the repository).
2. Open your terminal and navigate into the project folder:
   ```bash
   cd NoisifyVHS
   ```
3. *(Optional)* If you didn't install `numpy` via your system package manager, install it via `pip`:
   ```bash
   pip install -r requirements.txt
   ```
4. Launch the app:
   ```bash
   python3 noisifyvhs.py
   ```
