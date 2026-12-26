# subalign

**subalign** is a **next-generation, AI-powered, high-precision subtitle synchronization tool** built to solve the tricky scenarios where traditional tools like `ffsubsync` and `alass-cli` frequently fail, produce erratic shifts, or get fooled by background music and sound effects.

---

## 🎯 Why subalign?

| Problem | ffsubsync / alass | subalign |
| :--- | :--- | :--- |
| **Noise & Music False Positives** | WebRTC VAD mistakes music and explosions for speech, locking onto the wrong scene. | **Faster-Whisper + Silero VAD + `no_speech_prob` filtering** eliminates non-speech audio and anchors strictly on real dialogue. |
| **Random / Erratic Offsets** | Cross-correlation can get stuck on local peaks and shift subtitles by $\pm 100$ seconds. | **RANSAC + Speech Rhythm Fingerprinting** rejects outliers and finds the mathematically optimal global alignment. |
| **FPS / Speed Drift** | Conversions like 23.976 $\leftrightarrow$ 25 FPS cause subtitles to gradually drift out of sync. | Automatically tests standard conversion ratios across 23.976, 24, 25 (PAL), 29.97 (NTSC), and 30 FPS (0.79x - 1.26x). |
| **Multiple Ad Breaks / Cuts** | TV broadcasts with commercial breaks cause cascading desynchronization after each cut. | **Recursive Multi-Cut Change-Point Analysis** splits episodes with 1, 2, or 3 ad breaks into segments and aligns each cleanly. |
| **Millisecond Precision (Snapping)** | Subtitles land roughly in place but do not lock tightly to spoken dialogue boundaries. | **$O(\log N)$ Snapper Engine** snaps subtitle start and end timestamps to speech boundaries with millisecond precision. |
| **Double / Multi-Episode Support** | Fails to recognize or mismatches releases like `S01E01-E02`. | Custom regex engine handles `S01E01-E02`, `1x01-02`, `Ep01`, and other naming patterns accurately. |
| **Verification & Confidence Score** | Saves broken output silently even when alignment fails. | Reports overlap percentage, confidence score, and a clear status summary after every run. |

---

## 🚀 Installation Guide

To analyze audio from video files, your system needs **FFmpeg** and **Python (>= 3.9)**.

### 1. Prerequisite: Install FFmpeg

* **Windows:** Open PowerShell as Administrator and run:
  ```powershell
  winget install Gyan.FFmpeg
  ```
* **Ubuntu / Debian:**
  ```bash
  sudo apt install ffmpeg
  ```
* **Fedora / RHEL:**
  ```bash
  sudo dnf install ffmpeg
  ```
* **Arch Linux:**
  ```bash
  sudo pacman -S ffmpeg
  ```
* **macOS:**
  ```bash
  brew install ffmpeg
  ```

---

### 2. Platform-Specific Installation

Clone the repository:
```bash
git clone https://github.com/fat1h-ozturk/subalign.git
cd subalign
```

---

#### 🪟 Windows Installation (via `pipx` - Recommended)

On Windows, **`pipx`** lets you run `subalign` as a standalone command from any folder (C:\, D:\, etc.).

1. **Make sure `pipx` is installed:**
   ```powershell
   pip install pipx
   pipx ensurepath
   ```
   *(Note: After running `pipx ensurepath`, close and reopen your terminal once).*

2. **Install `subalign`:**
   ```powershell
   pipx install .
   ```

> **All set!** You can now run `subalign` directly from PowerShell, Command Prompt, or Windows Terminal in any directory.

---

#### 🐧 Linux & macOS Installation

Choose any of the following methods:

##### Option A: Automated Install Script (Easiest)
The included script sets up a virtual environment, installs dependencies, and creates a global CLI symlink:
```bash
./install.sh
```

##### Option B: Install with `pipx`
```bash
pipx install .
```

##### Option C: Standard Python Virtual Environment (`venv`)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Create a global symlink so you can run it from any directory:
mkdir -p ~/.local/bin
ln -sf $(pwd)/.venv/bin/subalign ~/.local/bin/subalign
```

---

## 💻 Usage Guide

Once installed, open a terminal in **any folder** and run `subalign` directly.

### 1. Batch TV Show / Movie Sync (`batch` or `.`)
Automatically discovers all video and subtitle files in the target directory, synchronizes them in order, and saves outputs as `.<lang>[synced].srt`:

```bash
# Sync English subtitles (.en.srt, default) in the current directory:
subalign .
# (or using the explicit subcommand: subalign batch)

# Sync Turkish subtitles (.tr.srt) in the current directory:
subalign . --sub tr
# (Outputs are saved as Show.S01E01.tr[synced].srt)

# Sync German subtitles (.de.srt) with English audio for maximum accuracy:
subalign . --sub de --lang en

# Sync another directory by path:
subalign "D:\Shows\The Walking Dead\Season 03" --sub tr
```

* **Multi-Language Subtitle Targeting (`--sub`):** Even if a folder contains `.en.srt`, `.tr.srt`, and `.de.srt` side by side, `--sub tr` or `--sub de` targets only the language you specify (defaults to `en`, or use `--sub all` for every language).
* **Smart Episode Matching:** Accurately pairs `S01E01`, `1x01`, and double-episode files like `S01E01-E02` / `1x01-02`.
* **In-Memory Model Caching:** The AI model is loaded once and reused across episodes, making subsequent episodes significantly faster.
* **Resume Support:** Files that already have a `[synced].srt` output are skipped automatically (pass `--force` to re-process them).

---

### 2. Sync a Single File (`sync`)
Synchronize a specific video and subtitle pair:
```bash
subalign sync movie.mkv subtitles_en.srt -o synced_en.srt
```

#### 💡 Tip: Parameters for Maximum Precision
```bash
# Provide an audio language hint and a larger Whisper model for challenging audio:
subalign sync movie.mkv subtitles_en.srt --lang en --model small

# Tighten dialogue segmentation for fast-paced TV shows:
subalign sync episode.mkv subtitles_en.srt --vad-silence 150
```

---

### 3. Embedded Subtitle Shortcut (`--use-embedded`)
If your video already contains an embedded subtitle track (e.g., original English captions), `subalign` can skip audio analysis completely and lock your external subtitle to that reference in **around 2 seconds**:
```bash
subalign sync movie.mkv subtitles_tr.srt --use-embedded
# or in batch mode:
subalign batch --sub tr --use-embedded
```

---

### 4. Subtitle-to-Subtitle Sync (Sub-to-Sub)
If you already have an accurately timed reference subtitle in another language and an out-of-sync target subtitle, you can align them directly without touching the video or audio:
```bash
subalign sync english_ref.srt turkish_unsynced.srt -o turkish_synced.srt
```

---

### 5. Inspect Media Streams (`info`)
List the audio tracks and embedded subtitle streams inside a video file:
```bash
subalign info movie.mkv
```

---

## ⚙️ Parameters & Options

| Parameter | Command | Description |
| :--- | :--- | :--- |
| `-m, --model` | `sync`, `batch` | Whisper model size: `tiny`, `base`, `small`, `medium` *(Default: `base`; `small` is recommended for noisy audio)* |
| `--sub-lang, --sub` | `batch` | Target subtitle language to sync (e.g., `en`, `tr`, `de`, or `all` for all languages). *(Default: `en`)* |
| `--lang` | `sync`, `batch` | Spoken audio language of the source video (e.g., `en`, `tr`, `de`, `fr`). Skips auto-detection for better speed and accuracy. |
| `--vad-silence` | `sync`, `batch` | Minimum silence duration between speech segments in ms *(Default: `300`). Use `150-200` for fast dialogue.* |
| `-d, --device` | `sync`, `batch` | Compute device: `cpu`, `cuda`, or `auto` *(Default: `auto`)* |
| `--use-embedded` | `sync`, `batch` | Use an embedded subtitle stream as the reference when available, skipping audio analysis. |
| `--no-snap` | `sync`, `batch` | Disable millisecond-level dialogue snapping. |
| `-f, --force` | `batch` | Re-sync files even if a `[synced].srt` output already exists. |
| `-r, --recursive` | `batch` | Recursively scan subdirectories. |
| `-t, --threads` | `sync`, `batch` | Number of CPU threads to use *(Default: system core count)* |
| `-o, --output` | `sync` | Custom output file path *(Default: `<target>_synced.srt`)* |

---

## 🧪 Running Tests

The project is covered by 18 comprehensive unit and end-to-end integration tests:
```bash
pytest -v
```
