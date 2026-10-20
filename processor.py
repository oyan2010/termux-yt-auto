import os
import subprocess
import json
import requests
import random
import math
import hashlib
from pathlib import Path
from yt_dlp import YoutubeDL

BASE_DIR = Path(__file__).resolve().parent
TEMP_DIR = BASE_DIR / 'temp'
TEMP_DIR.mkdir(exist_ok=True)

with open(BASE_DIR / 'config.json', 'r', encoding='utf-8') as f:
    config = json.load(f)

def download_video_stream(url, vid_id):
    """Download original video stream for ghost overlay (video-only, no audio)."""
    video_path = str(TEMP_DIR / f"{vid_id}_video.mp4")
    if Path(video_path).exists():
        print(f"Ghost video already downloaded: {video_path}")
        return video_path

    ydl_opts_video = {
        'format': 'bestvideo[height<=720]',
        'outtmpl': str(TEMP_DIR / f"{vid_id}_video.%(ext)s"),
        'noprogress': False,
        'merge_output_format': 'mp4',
    }

    print(f"Downloading ghost video stream for {vid_id}...")
    try:
        with YoutubeDL(ydl_opts_video) as ydl:
            ydl.download([url])
        # yt-dlp may save as .webm if no mp4 bestvideo found — rename if needed
        if not Path(video_path).exists():
            for ext in ('webm', 'mkv', 'mov'):
                alt = str(TEMP_DIR / f"{vid_id}_video.{ext}")
                if Path(alt).exists():
                    Path(alt).rename(video_path)
                    break
    except Exception as e:
        print(f"[GHOST] Video download failed: {e}. Ghost overlay will be skipped.")
        return None

    if Path(video_path).exists():
        return video_path
    print("[GHOST] Video file not found after download. Ghost overlay will be skipped.")
    return None


def download_audio(url, vid_id):
    audio_path = str(TEMP_DIR / f"{vid_id}_audio.mp3")
    if Path(audio_path).exists():
        print(f"Audio already downloaded: {audio_path}")
        return audio_path
        
    ydl_opts_audio = {
        'format': 'bestaudio/best',
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}],
        'outtmpl': str(TEMP_DIR / f"{vid_id}_audio.%(ext)s"),
        'noprogress': False,
    }
    
    print(f"Downloading original audio for {vid_id}...")
    with YoutubeDL(ydl_opts_audio) as ydl:
        ydl.download([url])
        
    return audio_path

def get_duration(file_path):
    cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", file_path]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"ffprobe failed for {file_path}: {e.stderr.strip()}") from e

    out = (result.stdout or "").strip()
    if not out:
        raise RuntimeError(f"ffprobe returned empty duration for {file_path}")
    return float(out)

def trim_audio(audio_path, vid_id):
    trimmed_path = str(TEMP_DIR / f"{vid_id}_trimmed_audio.mp3")
    if Path(trimmed_path).exists():
        dur = get_duration(trimmed_path)
        print(f"Audio already trimmed. Duration: {dur}s")
        return trimmed_path, dur
        
    duration = get_duration(audio_path)
    trim_sec = config['processing']['trim_audio_end_seconds']
    new_duration = max(1.0, duration - trim_sec)
    
    print(f"Trimming audio: Original {duration}s -> New {new_duration}s")
    
    # Re-encode to avoid invalid MP3 frames when trimming with stream copy
    cmd = [
        "ffmpeg", "-y",
        "-i", audio_path,
        "-t", str(new_duration),
        "-vn",
        "-ar", "44100",
        "-ac", "2",
        "-c:a", "libmp3lame",
        "-b:a", "128k",
        trimmed_path,
    ]
    subprocess.run(cmd, check=True)
    return trimmed_path, new_duration

def fetch_pexels_videos(query, count=5):
    api_key = config['api_keys']['pexels']
    headers = {"Authorization": api_key}
    url = f"https://api.pexels.com/videos/search?query={query}&per_page=80&orientation=landscape"
    try:
        resp = requests.get(url, headers=headers, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        videos = data.get("videos", [])
        urls = []
        for v in videos:
            files = v.get("video_files", [])
            best = next((f for f in files if f["quality"] == "hd"), files[0] if files else None)
            if best:
                urls.append(best["link"])

        random.shuffle(urls)
        return urls[:count]
    except Exception as e:
        print(f"Error fetching Pexels: {e}")
    return []

def download_stock_file(url, out_path):
    r = requests.get(url, stream=True, timeout=30)
    r.raise_for_status()
    with open(out_path, 'wb') as f:
        for chunk in r.iter_content(chunk_size=1024*1024):
            if chunk:
                f.write(chunk)

def generate_search_query(title, tags_string):
    api_key = config['api_keys'].get('openrouter', '')
    list_ofkeywords_s = ["islamic", "night nature", "nature", "quran", "mosque", "moon", "peaceful nature", "aerial mountains"]

    # FIX: Title-aware keyword matching so relevant context from title/tags is used
    # instead of picking a fully random keyword (e.g. "moon" when title says "Islamic AI").
    KEYWORD_HINTS = {
        "islamic": "islamic",
        "islam": "islamic",
        "muslim": "islamic",
        "mufti": "mosque",
        "quran": "quran",
        "quraan": "quran",
        "allah": "quran",
        "masjid": "mosque",
        "mosque": "mosque",
        "namaz": "mosque",
        "prayer": "mosque",
        "ai": "aerial mountains",
        "generated": "peaceful nature",
        "speech": "islamic",
        "speeches": "islamic",
        "bayan": "islamic",
        "lecture": "islamic",
        "nature": "nature",
        "night": "night nature",
        "moon": "moon",
        "mountain": "aerial mountains",
    }

    combined_text = f"{(title or '').lower()} {(tags_string or '').lower()}"
    matched_keyword = None
    for word, keyword in KEYWORD_HINTS.items():
        if word in combined_text:
            matched_keyword = keyword
            break

    # FIX: When OpenRouter key is present, always try it first (was only 20% before)
    if api_key:
        default_query = matched_keyword or random.choice(list_ofkeywords_s)
        prompt = (
            f"Given this YouTube Short title: '{title}' and tags: '{tags_string}', "
            f"provide exactly ONE short, 1-3 word english search phrase that visually represents the core concept. "
            f"It should be perfect for searching Pexels stock footage (e.g., 'nature', 'city skyline', 'praying'). "
            f"Choose only from concepts like: {list_ofkeywords_s}. "
            f"Do not include symbols or extra text. DONT GIVE WORDS RELATED TO FEMALES LIKE GIRL ETC!"
        )

        models_to_try = [
            "meta-llama/llama-3.1-8b-instruct",
            "google/gemma-2-9b-it:free",
            "meta-llama/llama-3-8b-instruct:free"
        ]

        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

        for model in models_to_try:
            data = {"model": model, "messages": [{"role": "user", "content": prompt}]}
            try:
                print(f"Attempting query generation with model: {model}...")
                resp = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=data, timeout=12)
                if resp.status_code == 200:
                    content = resp.json()['choices'][0]['message']['content'].strip()
                    content = content.strip('\"\'').split('\n')[0]
                    if content:
                        print(f"OpenRouter success ({model}): {content}")
                        return content
                else:
                    print(f"Model {model} failed with status {resp.status_code}. Trying next...")
            except Exception as e:
                print(f"OpenRouter Error with {model}: {e}")

        # All OpenRouter models failed — fall back to title-matched keyword
        print(f"OpenRouter unavailable. Using title-matched keyword: {default_query}")
        return default_query

    # No API key — use title-matched keyword, not purely random
    if matched_keyword:
        print(f"Using title-matched keyword: {matched_keyword}")
        return matched_keyword

    chosen_kw = random.choice(list_ofkeywords_s)
    print(f"Using random keyword from provided list: {chosen_kw}")
    return chosen_kw

def ensure_stock_available(query, min_required=15):
    STOCK_RESERVE_DIR = BASE_DIR / "assets" / "stock_reserve"
    STOCK_RESERVE_DIR.mkdir(parents=True, exist_ok=True)
    
    cached_stocks = list(STOCK_RESERVE_DIR.glob("*.mp4"))
    if len(cached_stocks) >= min_required:
        return cached_stocks
        
    print(f"Not enough local stock ({len(cached_stocks)}). Fetching more from Pexels API to build reserve...")
    stock_urls = fetch_pexels_videos(query, count=20)
    if len(stock_urls) < 5:
         fallback_keywords = ["islamic", "night nature", "nature", "quran", "mosque", "moon", "peaceful nature", "aerial mountains"]
         query = random.choice(fallback_keywords)
         print(f"Validation failed or not enough videos. Falling back to keyword: {query}")
         stock_urls = fetch_pexels_videos(query, count=20)
         
    print(f"Downloading {len(stock_urls)} fresh stock clips to reserve...")
    for i, surl in enumerate(stock_urls):
        # Use stable hashing so the cache persists across runs
        clip_id = hashlib.md5(surl.encode("utf-8")).hexdigest()[:8]
        sf = str(STOCK_RESERVE_DIR / f"stock_{clip_id}.mp4")
        
        if not Path(sf).exists():
            temp_sf = str(TEMP_DIR / f"raw_{clip_id}.mp4")
            try:
                download_stock_file(surl, temp_sf)
                cmd_scale = [
                    "ffmpeg", "-y", "-i", temp_sf, 
                    "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1",
                    "-r", "24", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-an", sf
                ]
                subprocess.run(cmd_scale, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                cached_stocks.append(Path(sf))
            except Exception as e:
                print(f"Failed to process random clip {clip_id}: {e}")
            try: Path(temp_sf).unlink()
            except: pass
            
    return cached_stocks

def build_video_chunks(vid_id, tags_string, title, audio_path, duration, preset=None, ghost_video_path=None):
    query = generate_search_query(title, tags_string)
    
    CHUNKS_DIR = TEMP_DIR / vid_id
    CHUNKS_DIR.mkdir(exist_ok=True)
    
    logo_path = BASE_DIR / config.get('assets', {}).get('logo_path', 'assets/logo.jpg')
    bg_music_path = BASE_DIR / config.get('assets', {}).get('bg_music_path', 'assets/bg_music.mp3')
    font_path = str(BASE_DIR / 'assets' / 'Gulzar-Regular.ttf').replace('\\', '/')

    # Preset overrides config defaults
    p = preset or {}
    ticker_text     = p.get('ticker_text', config.get('processing', {}).get('ticker_text', ''))
    ticker_font_sz  = int(p.get('ticker_font_size', 42))
    ticker_color    = p.get('ticker_color', '#FFFFFF')
    bg_music_volume = float(p.get('bg_music_volume', config.get('processing', {}).get('bg_music_volume', 0.5)))
    brightness      = float(p.get('brightness', -0.08))
    contrast        = float(p.get('contrast',   1.15))
    saturation      = float(p.get('saturation', 1.08))
    use_vignette    = bool(p.get('vignette',    True))
    overlay_img_raw = p.get('overlay_image', '')
    overlay_pos     = p.get('overlay_position', 'top-right')
    overlay_scale   = int(p.get('overlay_scale', 150))
    use_ghost       = bool(p.get('ghost_overlay', False)) and ghost_video_path and Path(ghost_video_path).exists()

    # ── MODULE 7: Advanced Autonomy Randomization ─────────────────────────────
    # Randomize opacity (0.15–0.35), size (40%–60%), position, subtle filters
    ghost_opacity    = round(random.uniform(0.15, 0.35), 2) if use_ghost else 0.20
    ghost_size_pct   = round(random.uniform(0.40, 0.60), 2) if use_ghost else 0.50
    ghost_positions  = ['center', 'top-left', 'bottom-right']
    ghost_pos_choice = random.choice(ghost_positions) if use_ghost else 'center'

    # Random subtle color filter variation per run
    brightness = round(brightness + random.uniform(-0.03, 0.03), 3)
    contrast   = round(contrast   + random.uniform(-0.05, 0.05), 3)
    saturation = round(saturation + random.uniform(-0.05, 0.05), 3)

    # Random cut timing variation ±0.3s
    CUT_VARIATION = 0.3
    
    has_logo = logo_path.exists()
    has_bg_music = bg_music_path.exists()
    
    CHUNK_LENGTH = 60.0
    num_chunks = math.ceil(duration / CHUNK_LENGTH)
    print(f"Dividing video into {num_chunks} chunk(s) of ~{CHUNK_LENGTH}s for safe processing...")
    
    cached_stocks = ensure_stock_available(query, min_required=15)
    chunk_files = []
    
    for i in range(num_chunks):
        start_time = i * CHUNK_LENGTH
        # Random cut timing variation ±0.3s (MODULE 7 item 5)
        timing_offset = random.uniform(-CUT_VARIATION, CUT_VARIATION)
        start_time = max(0.0, start_time + timing_offset)
        dur = min(CHUNK_LENGTH, duration - (i * CHUNK_LENGTH))
        chunk_path = str(CHUNKS_DIR / f"chunk_{i}.mp4")
        chunk_files.append(chunk_path)
        
        if Path(chunk_path).exists():
            print(f"Chunk {i+1}/{num_chunks} already exists, skipping...")
            continue
            
        print(f"Building Chunk {i+1}/{num_chunks}... ({start_time}s - {start_time+dur}s)")
        
        # 1. Slice audio for this chunk
        chunk_audio = str(CHUNKS_DIR / f"chunk_{i}_audio.mp3")
        if not Path(chunk_audio).exists():
            # Re-encode to avoid stream-copy edge cases on MP3 cuts
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-ss", str(start_time),
                    "-t", str(dur),
                    "-i", audio_path,
                    "-vn",
                    "-ar", "44100",
                    "-ac", "2",
                    "-c:a", "libmp3lame",
                    "-b:a", "128k",
                    chunk_audio,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            
        # 2. Select random stock and prep visual layout
        random.shuffle(cached_stocks)
        base_clips = cached_stocks[:max(3, int(dur / 12) + 1)]

        # FIX: Loop stock by repeating clips in concat list (copy from start,
        # not freeze last frame). Calculate how many full loops we need.
        loops_needed = math.ceil(dur / max(1, len(base_clips) * 8)) + 1
        selected_stocks = []
        for _ in range(loops_needed):
            selected_stocks.extend(base_clips)

        chunk_concat_txt = str(CHUNKS_DIR / f"chunk_{i}_concat.txt")
        with open(chunk_concat_txt, 'w', encoding='utf-8') as f:
            for sf in selected_stocks:
                f.write(f"file '{Path(sf).resolve().as_posix()}'\n")
                
        chunk_merged_stock = str(CHUNKS_DIR / f"chunk_{i}_merged_stock.mp4")
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", chunk_concat_txt, "-c", "copy", chunk_merged_stock],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.CalledProcessError:
            # Fallback: concat+copy can fail if cached clips differ slightly
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-f", "concat", "-safe", "0",
                    "-i", chunk_concat_txt,
                    "-r", "24",
                    "-c:v", "libx264",
                    "-preset", "fast",
                    "-crf", "23",
                    "-pix_fmt", "yuv420p",
                    "-an",
                    chunk_merged_stock,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        
        # 3. Mux Final Chunk (Encode with libx264)
        # Stock is pre-looped in concat file — no stream_loop needed
        inputs = ["-y", "-i", chunk_merged_stock, "-i", chunk_audio]
        
        if has_bg_music:
            inputs.extend(["-stream_loop", "-1", "-i", str(bg_music_path)])
        # Logo input is added inside the filter block below
             
        filter_complex = []

        # ── Ghost overlay input (MODULE 2 TASK 4) ─────────────────────────────
        ghost_input_idx = None
        if use_ghost:
            inputs.extend(["-ss", str(start_time), "-t", str(dur), "-i", ghost_video_path])
            ghost_input_idx = 3 if has_bg_music else 2
        
        if has_bg_music:
            filter_complex.append(f"[1:a]volume=1.0[a1];[2:a]volume={bg_music_volume}[a2];[a1][a2]amix=inputs=2:duration=first[aout]")
            audio_map = "[aout]"
        else:
            filter_complex.append("[1:a]aresample=44100[aout]")
            audio_map = "[aout]"
            
        v_current = "[0:v]"
        
        # ── input index tracker (starts after audio inputs) ──────────────────
        extra_input_idx = 3 if has_bg_music else 2  # next available -i index
        if use_ghost:
            extra_input_idx += 1  # ghost video occupies one slot

        # ── Ghost overlay filter chain (MODULE 2 TASKS 4+5) ──────────────────
        if use_ghost and ghost_input_idx is not None:
            # Ghost position mapping
            pos_xy_map = {
                'center':       'x=(W-w)/2:y=(H-h)/2',
                'top-left':     'x=20:y=20',
                'bottom-right': 'x=W-w-20:y=H-h-20',
            }
            ghost_xy = pos_xy_map.get(ghost_pos_choice, 'x=(W-w)/2:y=(H-h)/2')
            # scale string: iw * ghost_size_pct (expressed as fraction)
            ghost_scale_expr = f"iw*{ghost_size_pct}"
            filter_complex.append(
                f"[{ghost_input_idx}:v]crop=ih:ih[ghost_sq];"
                f"[ghost_sq]scale={ghost_scale_expr}:-1[ghost_scaled];"
                f"[ghost_scaled]colorchannelmixer=aa={ghost_opacity}[ghost_alpha];"
                f"{v_current}[ghost_alpha]overlay={ghost_xy}[vout_ghost]"
            )
            v_current = "[vout_ghost]"

        # ── Logo overlay (from assets) ─────────────────────────────────────────
        if has_logo:
            inputs.extend(["-loop", "1", "-i", str(logo_path)])
            filter_complex.append(
                f"[{extra_input_idx}:v]scale=150:-1[logo_img];"
                f"{v_current}[logo_img]overlay=W-w-20:20[vout_logo]"
            )
            v_current = "[vout_logo]"
            extra_input_idx += 1

        # ── Custom image overlay from preset ───────────────────────────────────
        overlay_img_path = None
        if overlay_img_raw:
            candidate = Path(overlay_img_raw)
            if not candidate.is_absolute():
                candidate = BASE_DIR / overlay_img_raw
            if candidate.exists():
                overlay_img_path = str(candidate)
            else:
                print(f"[OVERLAY] Image not found: {candidate}, skipping")

        if overlay_img_path:
            # Position map for overlay
            pos_map = {
                'top-left':     'x=20:y=20',
                'top-right':    'x=W-w-20:y=20',
                'bottom-left':  'x=20:y=H-h-20',
                'bottom-right': 'x=W-w-20:y=H-h-20',
            }
            pos_str = pos_map.get(overlay_pos, 'x=W-w-20:y=20')
            inputs.extend(["-loop", "1", "-i", overlay_img_path])
            filter_complex.append(
                f"[{extra_input_idx}:v]scale={overlay_scale}:-1[ovr_img];"
                f"{v_current}[ovr_img]overlay={pos_str}[vout_ovr]"
            )
            v_current = "[vout_ovr]"
            extra_input_idx += 1

        # ── Ticker text via ASS subtitles (libass — proper Urdu/Nastaliq shaping) ──
        if ticker_text and ticker_text.strip():
            from text_overlay import render_text_png
            ticker_ass_path = str(CHUNKS_DIR / f"chunk_{i}_ticker.ass")
            fonts_dir = str(Path(font_path).parent).replace('\\', '/')
            ass_result = render_text_png(
                ticker_text, font_path, ticker_font_sz,
                ticker_color, 1920, ticker_ass_path,
                position="bottom-center", duration_s=dur + 5
            )
            if ass_result:
                # Use FFmpeg subtitles filter with fontsdir so libass finds the font
                ass_safe = ass_result.replace('\\', '/').replace(':', '\\:')
                fonts_safe = fonts_dir.replace(':', '\\:')
                filter_complex.append(
                    f"{v_current}subtitles='{ass_safe}':fontsdir='{fonts_safe}'[vout_ticker]"
                )
                v_current = "[vout_ticker]"
            else:
                print("[TICKER] Skipping ticker (ASS generation failed).")

        # ── Cinematic filter from preset ───────────────────────────────────────
        vignette_str = ",vignette=PI/4:mode=forward" if use_vignette else ""
        filter_complex.append(
            f"{v_current}"
            f"eq=brightness={brightness}:contrast={contrast}:saturation={saturation}"
            f"{vignette_str}"
            "[vout_final]"
        )
        video_map = "[vout_final]"
            
        cmd_mux = ["ffmpeg"] + inputs
        if filter_complex:
            cmd_mux.extend(["-filter_complex", ";".join(filter_complex)])
            
        cmd_mux.extend([
            "-map", video_map,
            "-map", audio_map,
            "-threads", "2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            "-c:a", "aac", "-b:a", "128k",
            "-t", str(dur), "-shortest",
            chunk_path
        ])
        
        try:
            subprocess.run(cmd_mux, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        except subprocess.CalledProcessError as e:
            err = (e.stderr or "").strip()
            if err:
                print("FFmpeg mux error (last lines):")
                print("\n".join(err.splitlines()[-30:]))
            raise
        
        # Cleanup temporary files for this chunk to keep space low
        try:
            Path(chunk_audio).unlink()
            Path(chunk_merged_stock).unlink()
            Path(chunk_concat_txt).unlink()
        except: pass
        
    print("All chunks completed successfully! Stitching them together...")
    final_output = str(BASE_DIR / f"{vid_id}_final.mp4")
    
    final_concat_txt = str(CHUNKS_DIR / "final_concat.txt")
    with open(final_concat_txt, 'w', encoding='utf-8') as f:
        for cf in chunk_files:
            f.write(f"file '{Path(cf).resolve().as_posix()}'\n")
            
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", final_concat_txt, "-c", "copy", final_output],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        # Fallback: re-encode final output if stream copy fails
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0",
                "-i", final_concat_txt,
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "23",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                final_output,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    
    print(f"Final Video Build Complete: {final_output}")
    return final_output

def process_pipeline(video_info, preset=None):
    vid_id = video_info['id']
    url    = video_info['URL']
    tags   = video_info.get('Tags', '')
    title  = video_info.get('Title', '')

    # 1. Download Audio
    audio_path = download_audio(url, vid_id)

    # 1b. Download ghost video stream (for ghost overlay if enabled in preset)
    ghost_video_path = download_video_stream(url, vid_id)

    # 2. Trim Audio
    trimmed_audio, new_duration = trim_audio(audio_path, vid_id)

    # 3. Build Final Video with Stock Footage (Chunked execution)
    final_video = build_video_chunks(
        vid_id, tags, title, trimmed_audio, new_duration,
        preset=preset, ghost_video_path=ghost_video_path
    )

    return final_video

def cleanup_and_rotate_stock(video_info):
    vid_id = video_info['id']
    title = video_info.get('Title', '')
    tags = video_info.get('Tags', '')
    
    # Wipe chunks folder and audio files
    try:
        import shutil
        shutil.rmtree(TEMP_DIR / vid_id, ignore_errors=True)
        # Also wipe the main audio ingredients for this specific video
        (TEMP_DIR / f"{vid_id}_audio.mp3").unlink(missing_ok=True)
        (TEMP_DIR / f"{vid_id}_trimmed_audio.mp3").unlink(missing_ok=True)
    except Exception as e:
        print(f"Cleanup error: {e}")

    # Visual Randomizer - Delete 10 random videos
    STOCK_RESERVE_DIR = BASE_DIR / "assets" / "stock_reserve"
    cached = list(STOCK_RESERVE_DIR.glob("*.mp4"))
    
    if len(cached) >= 10:
        to_delete = random.sample(cached, 10)
        for f in to_delete:
            try: f.unlink()
            except: pass
        print(f"Deleted 10 older stock clips to enforce random sequencing.")
    
    # Trigger download for 10 new videos
    print("Pre-fetching 10 new stock clips to replace deleted ones...")
    query = generate_search_query(title, tags)
    urls = fetch_pexels_videos(query, count=20)
    
    downloaded = 0
    for surl in urls:
        clip_id = hashlib.md5(surl.encode("utf-8")).hexdigest()[:8]
        sf = str(STOCK_RESERVE_DIR / f"stock_{clip_id}.mp4")
        if not Path(sf).exists():
            temp_sf = str(TEMP_DIR / f"raw_restock_{clip_id}.mp4")
            try:
                download_stock_file(surl, temp_sf)
                cmd_scale = [
                    "ffmpeg", "-y", "-i", temp_sf, 
                    "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1",
                    "-r", "24", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-an", sf
                ]
                subprocess.run(cmd_scale, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                downloaded += 1
            except Exception as e:
                pass
            try: Path(temp_sf).unlink()
            except: pass
            
        if downloaded >= 10:
            break
            
    print("Visual randomization cycle completed successfully.")

if __name__ == "__main__":
    pass
