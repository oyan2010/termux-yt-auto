# Termux YouTube Auto-Studio & Cloud Publisher 🎬📱

An automated YouTube creation and publishing engine engineered to run on **Termux (Android)** or local desktop servers. It handles video processing, audio-sync, dynamic text overlays, local database tracking, and automatic OAuth2 uploads to YouTube.

---

## 🌟 Key Features

- **Automated Video Processor**: Batch video editing with custom fonts, transitions, and audio-ducking via `ffmpeg` / `moviepy`.
- **Dynamic Text Overlays**: Automatically generates stylized overlays for captions, titles, and watermarks.
- **Auto-Upload to YouTube**: Authenticates with YouTube Data API v3 and publishes scheduled videos with tags, description, and custom thumbnail handling.
- **Embedded Studio Server**: Web-based monitoring UI and task manager built right into the app to inspect queue status on mobile or desktop.
- **Termux & Linux Optimized**: Ultra-lightweight resource footprint tailored for headless and Android Termux environments.

---

## 🛠️ Installation & Setup

1. **Clone the repository**:
   ```bash
   git clone https://github.com/oyan2010/termux-yt-auto.git
   cd termux-yt-auto
   ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure Google Cloud Credentials**:
   - Create a project on [Google Cloud Console](https://console.cloud.google.com/).
   - Enable **YouTube Data API v3**.
   - Download your OAuth 2.0 Client credentials and place them as `secrets/client_secret.json`.

4. **Run the Engine**:
   ```bash
   python main.py
   ```

## Responsible use

YouTube automation for your own channel/content only. Respect platform terms and copyright; do not use it for spam, impersonation or artificial engagement.
