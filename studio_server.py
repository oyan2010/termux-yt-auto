#!/usr/bin/env python3
"""
MansofAllah Video Studio Server
Run: python3 studio_server.py
Open: http://localhost:5000 in your phone browser
"""
from flask import Flask, request, jsonify, send_file
import json, io, base64, subprocess, os, traceback
from pathlib import Path
from copy import deepcopy

app = Flask(__name__)

BASE_DIR     = Path(__file__).resolve().parent
PRESETS_FILE = BASE_DIR / 'presets.json'
TEMP_DIR     = BASE_DIR / 'temp'
OVERLAY_DIR  = BASE_DIR / 'assets' / 'overlays'
SAMPLE_PATH  = TEMP_DIR / 'studio_preview_frame.jpg'

TEMP_DIR.mkdir(exist_ok=True)
OVERLAY_DIR.mkdir(parents=True, exist_ok=True)

# ── In-memory editor state (UI units) ────────────────────────────────────────
# brightness/contrast/saturation: -100 to +100, 0 = neutral
_state = {
    "brightness":        -8,
    "contrast":          15,
    "saturation":        8,
    "vignette":          True,
    "vignette_strength": 55,
    "ticker_text":       "",
    "ticker_font_size":  42,
    "ticker_color":      "#FFFFFF",
    "ticker_position":   "bottom-center",
    "overlay_image":     "",
    "overlay_position":  "top-right",
    "overlay_scale":     12,
    "ghost_overlay":     False,
}

# ── Helpers ──────────────────────────────────────────────────────────────────

def _load_presets():
    if not PRESETS_FILE.exists():
        return {"presets": []}
    with open(PRESETS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def _save_presets(data):
    with open(PRESETS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

def _ui_to_ffmpeg(s):
    """Convert UI (-100…+100) values to FFmpeg eq filter values."""
    return {
        "brightness": round(s["brightness"] / 100.0 * 0.5,  3),
        "contrast":   round(1.0 + s["contrast"]   / 100.0,  3),
        "saturation": round(1.0 + s["saturation"] / 100.0,  3),
        "vignette":   s["vignette"],
    }

def _ffmpeg_to_ui(p):
    """Convert saved FFmpeg preset values back to UI units."""
    return {
        "brightness":        int(round(p.get("brightness", 0)    / 0.5 * 100)),
        "contrast":          int(round((p.get("contrast",  1.0) - 1.0) * 100)),
        "saturation":        int(round((p.get("saturation",1.0) - 1.0) * 100)),
        "vignette":          p.get("vignette", True),
        "vignette_strength": 55,
        "ticker_text":       p.get("ticker_text",      ""),
        "ticker_font_size":  p.get("ticker_font_size", 42),
        "ticker_color":      p.get("ticker_color",     "#FFFFFF"),
        "ticker_position":   "bottom-center",
        "overlay_image":     p.get("overlay_image",    ""),
        "overlay_position":  p.get("overlay_position", "top-right"),
        "overlay_scale":     max(1, int(p.get("overlay_scale", 150) / 19.2)),
        "ghost_overlay":     p.get("ghost_overlay",    False),
    }

def _state_to_preset(s, name):
    """Convert UI state to a preset dict using FFmpeg values."""
    ff = _ui_to_ffmpeg(s)
    return {
        "name":             name,
        "brightness":       ff["brightness"],
        "contrast":         ff["contrast"],
        "saturation":       ff["saturation"],
        "vignette":         ff["vignette"],
        "ticker_text":      s.get("ticker_text", ""),
        "ticker_font_size": s.get("ticker_font_size", 42),
        "ticker_color":     s.get("ticker_color", "#FFFFFF"),
        "overlay_image":    s.get("overlay_image", ""),
        "overlay_position": s.get("overlay_position", "top-right"),
        "overlay_scale":    int(s.get("overlay_scale", 12) * 19.2),
        "bg_music_volume":  0.5,
        "ghost_overlay":    bool(s.get("ghost_overlay", False)),
        "auto":             True,
    }

# ── Image generation ─────────────────────────────────────────────────────────

def _get_sample_frame():
    if SAMPLE_PATH.exists():
        return SAMPLE_PATH
    stock_dir = BASE_DIR / 'assets' / 'stock_reserve'
    clips = list(stock_dir.glob('*.mp4')) if stock_dir.exists() else []
    if clips:
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-ss", "3", "-i", str(clips[0]),
                 "-frames:v", "1", "-vf", "scale=854:480", "-q:v", "3",
                 str(SAMPLE_PATH)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            if SAMPLE_PATH.exists():
                return SAMPLE_PATH
        except Exception:
            pass
    # Placeholder gradient
    try:
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new('RGB', (854, 480), (12, 12, 22))
        d = ImageDraw.Draw(img)
        for y in range(480):
            v = int(20 * (1 - y / 480))
            d.line([(0, y), (854, y)], fill=(v, v, v + 8))
        d.text((427, 230), "🕌  MansofAllah Studio", fill=(180, 150, 60), anchor='mm')
        d.text((427, 270), "No stock frame yet — add clips to assets/stock_reserve/",
               fill=(80, 80, 100), anchor='mm')
        img.save(str(SAMPLE_PATH), 'JPEG', quality=85)
    except Exception:
        pass
    return SAMPLE_PATH if SAMPLE_PATH.exists() else None

def _apply_vignette(img, strength):
    """Vignette using Pillow only (no numpy required)."""
    from PIL import Image as PI, ImageDraw
    W, H = img.size
    overlay = PI.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    steps = 60
    for k in range(steps):
        t = k / steps
        alpha = int(strength * 220 * t * t)
        margin = int(t * min(W, H) * 0.55)
        if margin >= W - margin or margin >= H - margin:
            continue
        d.ellipse([margin, margin, W - margin, H - margin],
                  outline=(0, 0, 0, alpha), width=2)
    base = img.convert('RGBA')
    merged = PI.alpha_composite(base, overlay)
    return merged.convert('RGB')

def _render_preview(s):
    """Generate a 854×480 preview JPEG, return as base64."""
    from PIL import Image, ImageEnhance, ImageDraw, ImageFont
    frame = _get_sample_frame()
    if frame and Path(frame).exists():
        img = Image.open(str(frame)).convert('RGB').resize((854, 480))
    else:
        img = Image.new('RGB', (854, 480), (12, 12, 22))

    # — Filters —
    br = 1.0 + s["brightness"] / 100.0 * 0.8
    ct = 1.0 + s["contrast"]   / 100.0 * 0.8
    st = 1.0 + s["saturation"] / 100.0 * 0.8
    img = ImageEnhance.Brightness(img).enhance(br)
    img = ImageEnhance.Contrast(img).enhance(ct)
    img = ImageEnhance.Color(img).enhance(st)
    if s.get("vignette"):
        img = _apply_vignette(img, s.get("vignette_strength", 55) / 100.0)

    # — Image overlay —
    ov_name = s.get("overlay_image", "").strip()
    if ov_name:
        ov_path = OVERLAY_DIR / ov_name
        if ov_path.exists():
            try:
                from PIL import Image as PI
                ovr  = PI.open(str(ov_path)).convert('RGBA')
                W, H = img.size
                new_w = max(10, int(W * s.get("overlay_scale", 12) / 100))
                new_h = int(ovr.height * new_w / ovr.width)
                ovr   = ovr.resize((new_w, new_h), PI.LANCZOS)
                pad   = 12
                pos   = s.get("overlay_position", "top-right")
                xy = {
                    "top-left":      (pad, pad),
                    "top-center":    ((W-new_w)//2, pad),
                    "top-right":     (W-new_w-pad, pad),
                    "middle-left":   (pad, (H-new_h)//2),
                    "middle-center": ((W-new_w)//2, (H-new_h)//2),
                    "middle-right":  (W-new_w-pad, (H-new_h)//2),
                    "bottom-left":   (pad, H-new_h-pad),
                    "bottom-center": ((W-new_w)//2, H-new_h-pad),
                    "bottom-right":  (W-new_w-pad, H-new_h-pad),
                }.get(pos, (W-new_w-pad, pad))
                base = img.convert('RGBA')
                base.paste(ovr, xy, mask=ovr)
                img = base.convert('RGB')
            except Exception as e:
                print(f"[OVERLAY] {e}")

    # — Text overlay via ASS subtitles + FFmpeg (proper Urdu/Nastaliq shaping) —
    text = s.get("ticker_text", "").strip()
    if text:
        font_path_obj = BASE_DIR / 'assets' / 'Gulzar-Regular.ttf'
        fsize         = int(s.get("ticker_font_size", 42) * 0.55)  # scale for 480p
        color_hex     = s.get("ticker_color", "#FFFFFF")
        pos           = s.get("ticker_position", "bottom-center")
        try:
            from text_overlay import render_text_png
            ass_path   = str(TEMP_DIR / "preview_ticker.ass")
            fonts_dir  = str(font_path_obj.parent)
            ass_result = render_text_png(
                text, str(font_path_obj), fsize, color_hex,
                854, ass_path, position=pos, duration_s=60.0
            )
            if ass_result:
                # Save current Pillow image to a temp JPEG, burn ASS via FFmpeg,
                # then reload the result back into Pillow
                tmp_in  = str(TEMP_DIR / "preview_pre_text.jpg")
                tmp_out = str(TEMP_DIR / "preview_post_text.jpg")
                img.save(tmp_in, 'JPEG', quality=92)
                ass_safe   = ass_result.replace('\\', '/').replace(':', '\\:')
                fonts_safe = fonts_dir.replace('\\', '/').replace(':', '\\:')
                ffmpeg_cmd = [
                    "ffmpeg", "-y", "-i", tmp_in,
                    "-vf", f"subtitles='{ass_safe}':fontsdir='{fonts_safe}'",
                    "-frames:v", "1", "-q:v", "2", tmp_out
                ]
                result = subprocess.run(
                    ffmpeg_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                if result.returncode == 0 and Path(tmp_out).exists():
                    from PIL import Image as PI
                    img = PI.open(tmp_out).convert('RGB')
        except Exception as e:
            print(f"[TEXT PREVIEW] ASS render failed: {e}")

    # — Ghost overlay preview (MODULE 4 TASK 9) —
    if s.get("ghost_overlay"):
        ghost_frame_path = TEMP_DIR / "studio_ghost_frame.jpg"
        W, H = img.size
        ghost_w = W // 2   # 50% of canvas width
        ghost_h = ghost_w  # square
        gx = (W - ghost_w) // 2
        gy = (H - ghost_h) // 2

        if ghost_frame_path.exists():
            # Blend real ghost frame at 20% opacity
            try:
                from PIL import Image as PI
                ghost_img = PI.open(str(ghost_frame_path)).convert('RGBA')
                ghost_img = ghost_img.resize((ghost_w, ghost_h), PI.LANCZOS)
                # Apply 20% opacity by modifying alpha channel
                r2, g2, b2, a2 = ghost_img.split()
                import PIL.ImageChops as IC
                a2 = a2.point(lambda x: int(x * 0.20))
                ghost_img.putalpha(a2)
                base = img.convert('RGBA')
                base.paste(ghost_img, (gx, gy), mask=ghost_img)
                img = base.convert('RGB')
            except Exception as e:
                print(f"[GHOST PREVIEW] Frame blend failed: {e}")
                # Fallback: gray placeholder
                from PIL import ImageDraw as ID2
                d_ghost = ID2.Draw(img)
                d_ghost.rectangle([gx, gy, gx + ghost_w, gy + ghost_h], fill=(128, 128, 128, 51))
        else:
            # Placeholder: semi-transparent centered gray square
            from PIL import Image as PI, ImageDraw as ID2
            ghost_overlay_img = PI.new('RGBA', (W, H), (0, 0, 0, 0))
            dg = ID2.Draw(ghost_overlay_img)
            dg.rectangle([gx, gy, gx + ghost_w, gy + ghost_h], fill=(128, 128, 128, 51))
            img = PI.alpha_composite(img.convert('RGBA'), ghost_overlay_img).convert('RGB')

    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=80)
    return base64.b64encode(buf.getvalue()).decode()

# ── Routes ────────────────────────────────────────────────────────────────────

@app.route('/api/preview', methods=['POST'])
def api_preview():
    global _state
    try:
        data = request.get_json(force=True) or {}
        _state.update(data)
        b64 = _render_preview(_state)
        return jsonify({"ok": True, "image": b64})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route('/api/state', methods=['GET'])
def api_state():
    return jsonify(_state)

@app.route('/api/presets', methods=['GET'])
def api_presets():
    data = _load_presets()
    return jsonify(data.get("presets", []))

@app.route('/api/presets/save', methods=['POST'])
def api_save_preset():
    body = request.get_json(force=True) or {}
    name = body.get("name", "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Name required"}), 400
    preset = _state_to_preset(_state, name)
    data   = _load_presets()
    # Replace if name exists
    data["presets"] = [p for p in data.get("presets", []) if p["name"] != name]
    data["presets"].append(preset)
    _save_presets(data)
    return jsonify({"ok": True})

@app.route('/api/presets/load/<name>', methods=['POST'])
def api_load_preset(name):
    global _state
    data    = _load_presets()
    presets = data.get("presets", [])
    match   = next((p for p in presets if p["name"] == name), None)
    if not match:
        return jsonify({"ok": False, "error": "Not found"}), 404
    _state = _ffmpeg_to_ui(match)
    b64    = _render_preview(_state)
    return jsonify({"ok": True, "state": _state, "image": b64})

@app.route('/api/presets/delete/<name>', methods=['DELETE'])
def api_delete_preset(name):
    data = _load_presets()
    before = len(data.get("presets", []))
    data["presets"] = [p for p in data.get("presets", []) if p["name"] != name]
    if len(data["presets"]) == before:
        return jsonify({"ok": False, "error": "Not found"}), 404
    _save_presets(data)
    return jsonify({"ok": True})

@app.route('/api/upload-overlay', methods=['POST'])
def api_upload_overlay():
    if 'file' not in request.files:
        return jsonify({"ok": False, "error": "No file"}), 400
    f    = request.files['file']
    name = f.filename or "overlay.png"
    dest = OVERLAY_DIR / name
    f.save(str(dest))
    return jsonify({"ok": True, "filename": name})

@app.route('/api/refresh-frame', methods=['POST'])
def api_refresh_frame():
    if SAMPLE_PATH.exists():
        SAMPLE_PATH.unlink()
    try:
        _get_sample_frame()
        b64 = _render_preview(_state)
        return jsonify({"ok": True, "image": b64})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route('/api/overlays', methods=['GET'])
def api_overlays():
    files = [f.name for f in OVERLAY_DIR.glob('*') if f.suffix.lower() in ('.png','.jpg','.jpeg','.webp')]
    return jsonify(files)

@app.route('/')
def index():
    return HTML

# ── HTML ──────────────────────────────────────────────────────────────────────
HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>MansofAllah Studio</title>
<style>
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
:root{
  --bg:#0c0c18;--surface:#14142a;--surface2:#1e1e3a;--border:#2a2a4a;
  --gold:#c9a227;--gold2:#e8bc2f;--text:#d0d0e8;--muted:#6668a0;
  --red:#e05555;--green:#55c97a;--radius:12px;--tab-h:52px
}
html,body{height:100%;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;font-size:14px;overscroll-behavior:none}
/* Layout */
#app{display:flex;flex-direction:column;height:100%;max-width:600px;margin:0 auto}
#header{display:flex;align-items:center;justify-content:space-between;padding:12px 16px;background:var(--surface);border-bottom:1px solid var(--border);flex-shrink:0}
#header h1{font-size:17px;font-weight:700;color:var(--gold);letter-spacing:.5px}
#header h1 span{font-size:11px;color:var(--muted);display:block;font-weight:400}
#preview-wrap{position:relative;background:#000;flex-shrink:0}
#preview-wrap img{width:100%;display:block;aspect-ratio:16/9;object-fit:cover}
#preview-spinner{position:absolute;inset:0;display:none;align-items:center;justify-content:center;background:rgba(0,0,0,.55)}
#preview-spinner.show{display:flex}
.spin{width:36px;height:36px;border:3px solid var(--border);border-top-color:var(--gold);border-radius:50%;animation:spin .8s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
#refresh-btn{position:absolute;bottom:8px;right:8px;background:rgba(0,0,0,.65);color:var(--gold);border:1px solid var(--gold);border-radius:8px;padding:5px 10px;font-size:12px;cursor:pointer}
/* Tabs */
#tabs{display:flex;background:var(--surface);border-bottom:1px solid var(--border);flex-shrink:0}
.tab{flex:1;height:var(--tab-h);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;cursor:pointer;color:var(--muted);border-bottom:2px solid transparent;transition:.2s;font-size:10px;font-weight:500}
.tab .ti{font-size:18px}
.tab.active{color:var(--gold);border-bottom-color:var(--gold)}
/* Panel */
#panels{flex:1;overflow-y:auto;-webkit-overflow-scrolling:touch}
.panel{display:none;padding:16px;gap:14px;flex-direction:column}
.panel.active{display:flex}
/* Controls */
.section-label{font-size:11px;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.8px;margin-bottom:2px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:14px;display:flex;flex-direction:column;gap:10px}
/* Slider row */
.sl-row{display:flex;align-items:center;gap:10px}
.sl-label{font-size:13px;min-width:90px;color:var(--text)}
.sl-wrap{flex:1;display:flex;align-items:center;gap:8px}
input[type=range]{flex:1;-webkit-appearance:none;appearance:none;height:5px;border-radius:3px;background:var(--border);outline:none;cursor:pointer}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:20px;height:20px;border-radius:50%;background:var(--gold);cursor:pointer;box-shadow:0 2px 6px rgba(0,0,0,.5)}
.sl-val{font-size:12px;color:var(--gold);font-weight:600;min-width:38px;text-align:right}
/* Toggle */
.toggle-row{display:flex;align-items:center;justify-content:space-between}
.toggle{position:relative;width:46px;height:26px;cursor:pointer}
.toggle input{opacity:0;width:0;height:0;position:absolute}
.toggle-track{position:absolute;inset:0;background:var(--border);border-radius:13px;transition:.25s}
.toggle input:checked + .toggle-track{background:var(--gold)}
.toggle-thumb{position:absolute;top:3px;left:3px;width:20px;height:20px;background:#fff;border-radius:50%;transition:.25s;box-shadow:0 1px 4px rgba(0,0,0,.4)}
.toggle input:checked ~ .toggle-thumb{transform:translateX(20px)}
/* Text input */
.ti-input{width:100%;background:var(--surface2);border:1px solid var(--border);border-radius:9px;padding:10px 12px;color:var(--text);font-size:14px;outline:none}
.ti-input:focus{border-color:var(--gold)}
/* Position grid */
.pos-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}
.pos-btn{background:var(--surface2);border:1px solid var(--border);border-radius:8px;height:36px;cursor:pointer;color:var(--muted);font-size:18px;transition:.15s;display:flex;align-items:center;justify-content:center}
.pos-btn.active{background:var(--gold);border-color:var(--gold);color:#000}
/* Color row */
.color-row{display:flex;align-items:center;gap:10px}
.color-row label{font-size:13px;flex:1}
input[type=color]{width:44px;height:34px;border:1px solid var(--border);border-radius:8px;cursor:pointer;background:none;padding:2px}
/* File upload */
.upload-area{border:2px dashed var(--border);border-radius:var(--radius);padding:20px;text-align:center;cursor:pointer;transition:.2s;color:var(--muted)}
.upload-area:active,.upload-area.hover{border-color:var(--gold);color:var(--gold)}
.upload-area .icon{font-size:28px;margin-bottom:6px}
.upload-area p{font-size:12px}
#file-input{display:none}
/* Overlay list */
.ovr-list{display:flex;flex-direction:column;gap:6px}
.ovr-item{display:flex;align-items:center;gap:8px;background:var(--surface2);border-radius:8px;padding:8px 10px;cursor:pointer;border:1px solid transparent}
.ovr-item.active{border-color:var(--gold)}
.ovr-thumb{width:36px;height:36px;object-fit:cover;border-radius:5px;background:var(--border)}
.ovr-name{flex:1;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* Presets */
.preset-item{display:flex;align-items:center;gap:8px;background:var(--surface2);border-radius:9px;padding:10px 12px}
.preset-name{flex:1;font-size:13px}
.btn-sm{padding:6px 12px;border-radius:7px;font-size:12px;font-weight:600;cursor:pointer;border:none;transition:.15s}
.btn-load{background:var(--gold);color:#000}
.btn-del{background:transparent;color:var(--red);border:1px solid var(--red)}
/* Bottom bar */
#bottom-bar{display:flex;gap:10px;padding:12px 16px;background:var(--surface);border-top:1px solid var(--border);flex-shrink:0}
#save-name{flex:1;background:var(--surface2);border:1px solid var(--border);border-radius:9px;padding:10px 12px;color:var(--text);font-size:13px;outline:none}
#save-name:focus{border-color:var(--gold)}
#btn-save{background:var(--gold);color:#000;border:none;border-radius:9px;padding:10px 18px;font-weight:700;font-size:13px;cursor:pointer;white-space:nowrap}
#btn-save:active{background:var(--gold2)}
/* Toast */
#toast{position:fixed;bottom:80px;left:50%;transform:translateX(-50%) translateY(20px);background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:10px 18px;font-size:13px;opacity:0;transition:.3s;pointer-events:none;z-index:99;white-space:nowrap}
#toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
#toast.ok{border-color:var(--green);color:var(--green)}
#toast.err{border-color:var(--red);color:var(--red)}
/* Misc */
.no-items{color:var(--muted);font-size:13px;text-align:center;padding:20px 0}
</style>
</head>
<body>
<div id="app">

  <!-- Header -->
  <div id="header">
    <h1>🕌 MansofAllah Studio<span>Visual Preset Editor</span></h1>
  </div>

  <!-- Preview -->
  <div id="preview-wrap">
    <img id="preview-img" src="" alt="Preview">
    <div id="preview-spinner"><div class="spin"></div></div>
    <button id="refresh-btn" onclick="refreshFrame()">⟳ New Frame</button>
  </div>

  <!-- Tabs -->
  <div id="tabs">
    <div class="tab active" data-tab="filters"  onclick="switchTab('filters')">
      <span class="ti">🎨</span>Filters
    </div>
    <div class="tab" data-tab="text"    onclick="switchTab('text')">
      <span class="ti">📝</span>Text
    </div>
    <div class="tab" data-tab="overlay" onclick="switchTab('overlay')">
      <span class="ti">🖼️</span>Overlay
    </div>
    <div class="tab" data-tab="presets" onclick="switchTab('presets')">
      <span class="ti">💾</span>Presets
    </div>
  </div>

  <!-- Panels -->
  <div id="panels">

    <!-- Filters -->
    <div class="panel active" id="panel-filters">
      <div class="card">
        <div class="section-label">Color & Light</div>
        <div class="sl-row">
          <span class="sl-label">☀️ Brightness</span>
          <div class="sl-wrap">
            <input type="range" id="sl-brightness" min="-100" max="100" value="-8"
              oninput="sliderChange('brightness',this.value)">
            <span class="sl-val" id="v-brightness">-8</span>
          </div>
        </div>
        <div class="sl-row">
          <span class="sl-label">⚡ Contrast</span>
          <div class="sl-wrap">
            <input type="range" id="sl-contrast" min="-100" max="100" value="15"
              oninput="sliderChange('contrast',this.value)">
            <span class="sl-val" id="v-contrast">+15</span>
          </div>
        </div>
        <div class="sl-row">
          <span class="sl-label">🎭 Saturation</span>
          <div class="sl-wrap">
            <input type="range" id="sl-saturation" min="-100" max="100" value="8"
              oninput="sliderChange('saturation',this.value)">
            <span class="sl-val" id="v-saturation">+8</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="section-label">Vignette (Dark Edges)</div>
        <div class="toggle-row">
          <span style="font-size:13px">Enable Vignette</span>
          <label class="toggle">
            <input type="checkbox" id="ck-vignette" checked
              onchange="toggleChange('vignette',this.checked)">
            <div class="toggle-track"></div>
            <div class="toggle-thumb"></div>
          </label>
        </div>
        <div class="sl-row" id="vignette-strength-row">
          <span class="sl-label">🌑 Strength</span>
          <div class="sl-wrap">
            <input type="range" id="sl-vignette-strength" min="0" max="100" value="55"
              oninput="sliderChange('vignette_strength',this.value)">
            <span class="sl-val" id="v-vignette_strength">55</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="section-label">Ghost Overlay (Original Video)</div>
        <div class="toggle-row">
          <span style="font-size:13px">Ghost Overlay (Original Video)</span>
          <label class="toggle">
            <input type="checkbox" id="ck-ghost-overlay"
              onchange="toggleChange('ghost_overlay',this.checked)">
            <div class="toggle-track"></div>
            <div class="toggle-thumb"></div>
          </label>
        </div>
        <p style="font-size:11px;color:var(--muted);margin-top:6px">Overlays original video at 20% opacity (center, 50% size). Requires ghost video download during processing.</p>
      </div>
    </div>

    <!-- Text -->
    <div class="panel" id="panel-text">
      <div class="card">
        <div class="section-label">Ticker Text (Urdu / English)</div>
        <textarea class="ti-input" id="txt-ticker" rows="3" placeholder="یہ ویڈیو صرف تعلیمی مقاصد کے لیے ہے"
          oninput="fieldChange('ticker_text',this.value)"></textarea>
      </div>
      <div class="card">
        <div class="section-label">Text Style</div>
        <div class="sl-row">
          <span class="sl-label">📏 Font Size</span>
          <div class="sl-wrap">
            <input type="range" id="sl-ticker-font" min="18" max="90" value="42"
              oninput="sliderChange('ticker_font_size',this.value)">
            <span class="sl-val" id="v-ticker_font_size">42</span>
          </div>
        </div>
        <div class="color-row">
          <label>🎨 Text Color</label>
          <input type="color" id="col-ticker" value="#FFFFFF"
            oninput="fieldChange('ticker_color',this.value)">
        </div>
      </div>
      <div class="card">
        <div class="section-label">Text Position</div>
        <div class="pos-grid" id="text-pos-grid">
          <button class="pos-btn" data-pos="top-left"      onclick="setPosText(this)">↖</button>
          <button class="pos-btn" data-pos="top-center"    onclick="setPosText(this)">↑</button>
          <button class="pos-btn" data-pos="top-right"     onclick="setPosText(this)">↗</button>
          <button class="pos-btn" data-pos="middle-left"   onclick="setPosText(this)">←</button>
          <button class="pos-btn" data-pos="middle-center" onclick="setPosText(this)">✛</button>
          <button class="pos-btn" data-pos="middle-right"  onclick="setPosText(this)">→</button>
          <button class="pos-btn active" data-pos="bottom-left"   onclick="setPosText(this)">↙</button>
          <button class="pos-btn" data-pos="bottom-center" onclick="setPosText(this)">↓</button>
          <button class="pos-btn" data-pos="bottom-right"  onclick="setPosText(this)">↘</button>
        </div>
      </div>
    </div>

    <!-- Overlay -->
    <div class="panel" id="panel-overlay">
      <div class="card">
        <div class="section-label">Upload Image</div>
        <div class="upload-area" onclick="document.getElementById('file-input').click()"
             ondragover="this.classList.add('hover')" ondragleave="this.classList.remove('hover')">
          <div class="icon">📤</div>
          <p>Tap to upload image overlay<br><small>PNG, JPG, WEBP</small></p>
        </div>
        <input type="file" id="file-input" accept="image/*" onchange="uploadOverlay(this)">
      </div>
      <div class="card">
        <div class="section-label">Saved Images</div>
        <div class="ovr-list" id="ovr-list"><p class="no-items">No images uploaded yet</p></div>
      </div>
      <div class="card">
        <div class="section-label">Size & Position</div>
        <div class="sl-row">
          <span class="sl-label">📐 Size</span>
          <div class="sl-wrap">
            <input type="range" id="sl-ovr-scale" min="2" max="60" value="12"
              oninput="sliderChange('overlay_scale',this.value)">
            <span class="sl-val" id="v-overlay_scale">12%</span>
          </div>
        </div>
        <div class="section-label" style="margin-top:4px">Position</div>
        <div class="pos-grid" id="ovr-pos-grid">
          <button class="pos-btn" data-pos="top-left"      onclick="setPosOvr(this)">↖</button>
          <button class="pos-btn" data-pos="top-center"    onclick="setPosOvr(this)">↑</button>
          <button class="pos-btn active" data-pos="top-right" onclick="setPosOvr(this)">↗</button>
          <button class="pos-btn" data-pos="middle-left"   onclick="setPosOvr(this)">←</button>
          <button class="pos-btn" data-pos="middle-center" onclick="setPosOvr(this)">✛</button>
          <button class="pos-btn" data-pos="middle-right"  onclick="setPosOvr(this)">→</button>
          <button class="pos-btn" data-pos="bottom-left"   onclick="setPosOvr(this)">↙</button>
          <button class="pos-btn" data-pos="bottom-center" onclick="setPosOvr(this)">↓</button>
          <button class="pos-btn" data-pos="bottom-right"  onclick="setPosOvr(this)">↘</button>
        </div>
      </div>
    </div>

    <!-- Presets -->
    <div class="panel" id="panel-presets">
      <div class="card">
        <div class="section-label">Saved Presets</div>
        <div id="presets-list"><p class="no-items">Loading...</p></div>
      </div>
    </div>

  </div><!-- /panels -->

  <!-- Bottom bar -->
  <div id="bottom-bar">
    <input type="text" id="save-name" placeholder="Preset name…">
    <button id="btn-save" onclick="savePreset()">💾 Save</button>
  </div>

</div><!-- /app -->
<div id="toast"></div>

<script>
// ── State ────────────────────────────────────────────────────────────────────
let S = {
  brightness:-8, contrast:15, saturation:8,
  vignette:true, vignette_strength:55,
  ticker_text:"", ticker_font_size:42, ticker_color:"#FFFFFF",
  ticker_position:"bottom-left",
  overlay_image:"", overlay_position:"top-right", overlay_scale:12
};
let previewTimer = null;

// ── Boot ─────────────────────────────────────────────────────────────────────
window.addEventListener('DOMContentLoaded', () => {
  loadOverlays();
  loadPresets();
  requestPreview(true);  // initial preview
});

// ── Tabs ─────────────────────────────────────────────────────────────────────
function switchTab(name) {
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.tab === name));
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'panel-' + name));
  if (name === 'presets') loadPresets();
  if (name === 'overlay') loadOverlays();
}

// ── Controls → state ─────────────────────────────────────────────────────────
function sliderChange(key, val) {
  val = parseInt(val);
  S[key] = val;
  const el = document.getElementById('v-' + key);
  if (el) {
    if (key === 'overlay_scale') el.textContent = val + '%';
    else if (key === 'ticker_font_size' || key === 'vignette_strength') el.textContent = val;
    else el.textContent = (val > 0 ? '+' : '') + val;
  }
  schedulePreview();
}
function fieldChange(key, val) { S[key] = val; schedulePreview(); }
function toggleChange(key, checked) {
  S[key] = checked;
  if (key === 'vignette') {
    document.getElementById('vignette-strength-row').style.opacity = checked ? '1' : '.4';
  }
  schedulePreview();
}
function setPosText(btn) {
  document.querySelectorAll('#text-pos-grid .pos-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  S.ticker_position = btn.dataset.pos;
  schedulePreview();
}
function setPosOvr(btn) {
  document.querySelectorAll('#ovr-pos-grid .pos-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  S.overlay_position = btn.dataset.pos;
  schedulePreview();
}

// ── Preview ───────────────────────────────────────────────────────────────────
function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(() => requestPreview(), 450);
}

async function requestPreview(initial = false) {
  const spinner = document.getElementById('preview-spinner');
  spinner.classList.add('show');
  try {
    const r = await fetch('/api/preview', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(S)
    });
    const data = await r.json();
    if (data.ok) {
      document.getElementById('preview-img').src = 'data:image/jpeg;base64,' + data.image;
    }
  } catch (e) {
    if (!initial) toast('Preview failed: ' + e.message, true);
  } finally {
    spinner.classList.remove('show');
  }
}

async function refreshFrame() {
  const spinner = document.getElementById('preview-spinner');
  spinner.classList.add('show');
  try {
    const r    = await fetch('/api/refresh-frame', { method: 'POST' });
    const data = await r.json();
    if (data.ok) document.getElementById('preview-img').src = 'data:image/jpeg;base64,' + data.image;
    else toast(data.error, true);
  } finally { spinner.classList.remove('show'); }
}

// ── Overlay upload ────────────────────────────────────────────────────────────
async function uploadOverlay(input) {
  if (!input.files.length) return;
  const fd = new FormData();
  fd.append('file', input.files[0]);
  const r    = await fetch('/api/upload-overlay', { method: 'POST', body: fd });
  const data = await r.json();
  if (data.ok) { toast('Image uploaded!'); loadOverlays(); }
  else toast(data.error, true);
  input.value = '';
}

async function loadOverlays() {
  const list = document.getElementById('ovr-list');
  const files = await (await fetch('/api/overlays')).json();
  if (!files.length) { list.innerHTML = '<p class="no-items">No images uploaded yet</p>'; return; }
  list.innerHTML = files.map(f => `
    <div class="ovr-item ${S.overlay_image===f?'active':''}" onclick="selectOverlay('${f}',this)">
      <img class="ovr-thumb" src="/api/overlay-thumb/${encodeURIComponent(f)}" onerror="this.style.display='none'">
      <span class="ovr-name">${f}</span>
      <span style="color:var(--muted);font-size:18px">${S.overlay_image===f?'✓':''}</span>
    </div>`).join('');
}

function selectOverlay(name, el) {
  S.overlay_image = S.overlay_image === name ? '' : name;
  document.querySelectorAll('.ovr-item').forEach(i => i.classList.remove('active'));
  if (S.overlay_image) el.classList.add('active');
  schedulePreview();
}

// ── Presets ───────────────────────────────────────────────────────────────────
async function loadPresets() {
  const list = document.getElementById('presets-list');
  const data = await (await fetch('/api/presets')).json();
  if (!data.length) { list.innerHTML = '<p class="no-items">No presets saved yet</p>'; return; }
  list.innerHTML = data.map(p => `
    <div class="preset-item">
      <span class="preset-name">🎬 ${p.name}</span>
      <button class="btn-sm btn-load" onclick="loadPreset('${encodeURIComponent(p.name)}')">Load</button>
      <button class="btn-sm btn-del"  onclick="deletePreset('${encodeURIComponent(p.name)}')">✕</button>
    </div>`).join('');
}

async function loadPreset(encodedName) {
  const name = decodeURIComponent(encodedName);
  const spinner = document.getElementById('preview-spinner');
  spinner.classList.add('show');
  try {
    const r    = await fetch('/api/presets/load/' + encodeURIComponent(name), { method: 'POST' });
    const data = await r.json();
    if (!data.ok) { toast(data.error, true); return; }
    // Sync UI with loaded state
    S = data.state;
    syncUIFromState();
    document.getElementById('preview-img').src = 'data:image/jpeg;base64,' + data.image;
    document.getElementById('save-name').value = name;
    toast('Loaded: ' + name);
  } finally { spinner.classList.remove('show'); }
}

async function deletePreset(encodedName) {
  const name = decodeURIComponent(encodedName);
  if (!confirm('Delete preset "' + name + '"?')) return;
  const r = await fetch('/api/presets/delete/' + encodeURIComponent(name), { method: 'DELETE' });
  const d = await r.json();
  if (d.ok) { toast('Deleted'); loadPresets(); }
  else toast(d.error, true);
}

async function savePreset() {
  const name = document.getElementById('save-name').value.trim();
  if (!name) { toast('Enter a preset name first', true); return; }
  const r = await fetch('/api/presets/save', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ name })
  });
  const d = await r.json();
  if (d.ok) { toast('Saved: ' + name); loadPresets(); }
  else toast(d.error, true);
}

// ── Sync UI sliders/inputs from S ────────────────────────────────────────────
function syncUIFromState() {
  const ids = {
    brightness:'sl-brightness', contrast:'sl-contrast', saturation:'sl-saturation',
    vignette_strength:'sl-vignette-strength', ticker_font_size:'sl-ticker-font',
    overlay_scale:'sl-ovr-scale'
  };
  for (const [key, slId] of Object.entries(ids)) {
    const el = document.getElementById(slId);
    if (el) { el.value = S[key]; sliderChange(key, S[key]); }
  }
  const ck = document.getElementById('ck-vignette');
  if (ck) ck.checked = S.vignette;
  const ckGhost = document.getElementById('ck-ghost-overlay');
  if (ckGhost) ckGhost.checked = S.ghost_overlay;
  document.getElementById('vignette-strength-row').style.opacity = S.vignette ? '1' : '.4';
  const ta = document.getElementById('txt-ticker');
  if (ta) ta.value = S.ticker_text || '';
  const col = document.getElementById('col-ticker');
  if (col) col.value = S.ticker_color || '#FFFFFF';
  // Position grids
  document.querySelectorAll('#text-pos-grid .pos-btn').forEach(b =>
    b.classList.toggle('active', b.dataset.pos === S.ticker_position));
  document.querySelectorAll('#ovr-pos-grid .pos-btn').forEach(b =>
    b.classList.toggle('active', b.dataset.pos === S.overlay_position));
}

// ── Toast ─────────────────────────────────────────────────────────────────────
function toast(msg, err = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = 'show ' + (err ? 'err' : 'ok');
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.className = '', 2800);
}
</script>
</body>
</html>"""

# Add the overlay-thumb route properly (outside the HTML string)
@app.route('/api/overlay-thumb/<name>')
def overlay_thumb(name):
    p = OVERLAY_DIR / name
    if p.exists():
        return send_file(str(p))
    return '', 404

if __name__ == '__main__':
    import socket
    # Get local IP for accessing from same WiFi
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.0.0.0', 80))
        local_ip = s.getsockname()[0]
    except Exception:
        local_ip = '127.0.0.1'
    finally:
        s.close()

    print("\n" + "="*50)
    print("  🕌  MansofAllah Video Studio")
    print("="*50)
    print(f"  Phone browser : http://localhost:5000")
    print(f"  Same WiFi     : http://{local_ip}:5000")
    print("="*50)
    print("  Ctrl+C to stop\n")
    app.run(host='0.0.0.0', port=5000, debug=True, threaded=True)
