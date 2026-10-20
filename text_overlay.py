"""
text_overlay.py
Renders Urdu / Arabic / English ticker text via ASS subtitles burned by FFmpeg.

ASS subtitles use libass which supports full OpenType shaping (Nastaliq, RTL, ligatures)
— far superior to Pillow's FreeType for Urdu.

Public API (unchanged for processor.py compatibility):
    render_text_png(...)   → now generates .ass file, returns its path
    generate_ass(...)      → lower-level: just build the .ass file
"""
from pathlib import Path


# ── Colour helpers ────────────────────────────────────────────────────────────

def _hex_to_ass_color(hex_color: str) -> str:
    """Convert '#RRGGBB' → ASS '&H00BBGGRR' (ASS stores BGR, not RGB)."""
    h = hex_color.lstrip('#')
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"&H00{b:02X}{g:02X}{r:02X}"


# ── Position → ASS Alignment ─────────────────────────────────────────────────
# ASS numpad alignment: 1=bot-left 2=bot-center 3=bot-right
#                       4=mid-left 5=mid-center 6=mid-right
#                       7=top-left 8=top-center 9=top-right
_POS_TO_ALIGN = {
    "bottom-left":   1,
    "bottom-center": 2,
    "bottom-right":  3,
    "middle-left":   4,
    "middle-center": 5,
    "middle-right":  6,
    "top-left":      7,
    "top-center":    8,
    "top-right":     9,
}


# ── Core ASS generator ────────────────────────────────────────────────────────

def generate_ass(
    text: str,
    font_name: str,
    font_size: int,
    color_hex: str,
    out_path: str,
    position: str = "bottom-center",
    duration_s: float = 3600.0,
    video_width: int = 1920,
    video_height: int = 1080,
) -> str | None:
    """
    Write an ASS subtitle file that burns `text` onto the video frame.

    Parameters
    ----------
    text         : Urdu/Arabic/English string to display
    font_name    : font family name as known to libass (e.g. 'Gulzar')
    font_size    : point size (for 1080p video)
    color_hex    : text colour '#RRGGBB'
    out_path     : where to save the .ass file
    position     : one of the 9 grid positions ('bottom-center', 'top-right', …)
    duration_s   : how long the text should appear (default = whole video)
    video_width  : used for PlayResX
    video_height : used for PlayResY

    Returns
    -------
    out_path (str) on success, None on failure.
    """
    if not text or not text.strip():
        return None

    align = _POS_TO_ALIGN.get(position, 2)
    ass_color = _hex_to_ass_color(color_hex)

    # Outline + shadow for readability over any background
    outline_color = "&H00000000"   # black outline
    shadow_color  = "&H80000000"   # 50% opaque black shadow

    # Duration formatted as H:MM:SS.cs
    def _fmt(secs):
        h  = int(secs // 3600)
        m  = int((secs % 3600) // 60)
        s  = secs % 60
        cs = int(round((s - int(s)) * 100))
        return f"{h}:{int(s//1):02d}:{cs:02d}.{m:02d}"  # wrong, fix below

    def _fmt_ass(total_secs: float) -> str:
        h  = int(total_secs // 3600)
        rem = total_secs - h * 3600
        m  = int(rem // 60)
        s  = rem - m * 60
        cs = int(round(s * 100)) % 100
        return f"{h}:{m:02d}:{int(s):02d}.{cs:02d}"

    start = _fmt_ass(0.0)
    end   = _fmt_ass(duration_s)

    ass = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{ass_color},&H00000000,{outline_color},{shadow_color},0,0,0,0,100,100,0,0,1,3,1,{align},40,40,30,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,{start},{end},Default,,0,0,0,,{text}
"""

    try:
        Path(out_path).write_text(ass, encoding='utf-8-sig')
        return str(out_path)
    except Exception as e:
        print(f"[TEXT_OVERLAY] Failed to write ASS file: {e}")
        return None


# ── Compatibility shim (used by processor.py) ─────────────────────────────────

def render_text_png(
    text: str,
    font_path: str,
    font_size: int,
    color_hex: str,
    canvas_width: int,
    out_path: str,
    position: str = "bottom-center",
    duration_s: float = 3600.0,
) -> str | None:
    """
    Legacy name kept so processor.py import doesn't break.
    Now generates an .ass subtitle file instead of a PNG.

    Returns the path to the generated .ass file (caller must use
    FFmpeg 'subtitles=' filter instead of 'overlay=' filter).
    """
    # Derive font family name from font file path
    font_name = Path(font_path).stem  # e.g. 'Gulzar-Regular' → use as-is
    # libass resolves fonts by family name; if the .ttf is in the same dir
    # we pass fontsdir to FFmpeg so it finds it without system installation.
    ass_path = str(Path(out_path).with_suffix('.ass'))

    video_height = 1080
    # Scale font size proportionally if canvas_width implies non-1080p
    # (canvas_width 1920 → 1080p, 854 → 480p)
    if canvas_width < 1000:
        font_size = max(12, int(font_size * canvas_width / 1920))
        video_height = int(canvas_width * 9 / 16)

    return generate_ass(
        text=text,
        font_name=font_name,
        font_size=font_size,
        color_hex=color_hex,
        out_path=ass_path,
        position=position,
        duration_s=duration_s,
        video_width=canvas_width,
        video_height=video_height,
    )
