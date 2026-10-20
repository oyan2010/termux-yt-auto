#!/usr/bin/env python3
"""
MansofAllah Video AI Engine
==============================
Entry point for everything. Run: python3 engine.py

Options:
  1. Run Agent   — pick a preset, auto-find & process a video
  2. Edit Presets — create / modify / delete presets
"""
import json
import sys
from copy import deepcopy
from pathlib import Path

BASE_DIR     = Path(__file__).resolve().parent
PRESETS_FILE = BASE_DIR / 'presets.json'

DEFAULT_PRESET = {
    "name":             "New Preset",
    "brightness":       -0.08,
    "contrast":         1.15,
    "saturation":       1.08,
    "vignette":         True,
    "ticker_text":      "",
    "ticker_font_size": 42,
    "ticker_color":     "#FFFFFF",
    "overlay_image":    "",
    "overlay_position": "top-right",
    "overlay_scale":    150,
    "bg_music_volume":  0.5,
    "ghost_overlay":    False,
    "auto":             True,
}

# ── Preset storage ────────────────────────────────────────────────────────────

def load_presets():
    if not PRESETS_FILE.exists():
        data = {"presets": [deepcopy(DEFAULT_PRESET)]}
        _save(data)
        return data
    with open(PRESETS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def _save(data):
    with open(PRESETS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

# ── UI helpers ────────────────────────────────────────────────────────────────

def _hr(char='═', n=42):
    print(char * n)

def _header():
    print()
    _hr()
    print("   🕌  MansofAllah Video AI Engine")
    _hr()

def _pick(items, label="Choose"):
    for i, item in enumerate(items, 1):
        name = item['name'] if isinstance(item, dict) else item
        print(f"  {i}. {name}")
    print()
    while True:
        raw = input(f"{label} (number): ").strip()
        try:
            n = int(raw)
            if 1 <= n <= len(items):
                return items[n - 1]
        except ValueError:
            pass
        print("  Invalid — try again.")

def _ask(label, current, cast=str):
    """Prompt for a value; empty input keeps current."""
    raw = input(f"  {label} [{current}]: ").strip()
    if raw == '':
        return current
    try:
        if cast == bool:
            return raw.lower() in ('true', '1', 'yes', 'y')
        return cast(raw)
    except (ValueError, TypeError):
        print(f"  ⚠  Invalid — keeping: {current}")
        return current

# ── Preset editor ─────────────────────────────────────────────────────────────

FIELDS = [
    # (key,               label,                                      cast,  note)
    ('name',             'Preset name',                               str,   ''),
    ('brightness',       'Brightness',                                float, '-0.2 dark  →  0.2 bright'),
    ('contrast',         'Contrast',                                  float, '1.0 normal, 1.2 punchy'),
    ('saturation',       'Saturation',                                float, '1.0 normal, 1.2 vivid'),
    ('vignette',         'Vignette (dark edges)',                     bool,  'True / False'),
    ('ticker_text',      'Ticker text (Urdu/English, blank = off)',   str,   ''),
    ('ticker_font_size', 'Ticker font size',                          int,   ''),
    ('ticker_color',     'Ticker text colour',                        str,   '#FFFFFF = white'),
    ('overlay_image',    'Overlay image path (blank = none)',         str,   'e.g. assets/logo.jpg'),
    ('overlay_position', 'Overlay corner',                            str,   'top-right / top-left / bottom-right / bottom-left'),
    ('overlay_scale',    'Overlay width (px)',                        int,   ''),
    ('bg_music_volume',  'BG music volume',                           float, '0.0 silent  →  1.0 full'),
    ('ghost_overlay',    'Ghost overlay (original video)',            bool,  'True = overlay original video at 20% opacity'),
    ('auto',             'Include in autonomous mode',                bool,  'True = eligible for auto preset selection'),
]

def _edit(preset):
    print(f"\n── Editing: \"{preset['name']}\" ──")
    print("  Press Enter to keep current value.\n")
    for key, label, cast, note in FIELDS:
        full_label = f"{label}  ({note})" if note else label
        preset[key] = _ask(full_label, preset.get(key, DEFAULT_PRESET.get(key, '')), cast)
    print(f"\n  ✅ Preset \"{preset['name']}\" updated.")
    return preset

def preset_editor():
    data    = load_presets()
    presets = data['presets']

    _hr('-')
    print("  Preset Editor")
    _hr('-')
    print("  1. Create new preset")
    print("  2. Edit existing preset")
    print("  3. Delete preset")
    print("  4. Back")
    choice = input("\n  Choice: ").strip()

    if choice == '1':
        p = deepcopy(DEFAULT_PRESET)
        p['name'] = input("\n  Name for new preset: ").strip() or "New Preset"
        p = _edit(p)
        presets.append(p)
        _save(data)
        print(f"\n  💾 Preset \"{p['name']}\" saved!")

    elif choice == '2':
        if not presets:
            print("  No presets yet. Create one first.")
            return
        print("\n  Which preset to edit?")
        p   = _pick(presets)
        idx = presets.index(p)
        presets[idx] = _edit(deepcopy(p))
        _save(data)
        print(f"\n  💾 Saved!")

    elif choice == '3':
        if len(presets) <= 1:
            print("  Cannot delete the only preset.")
            return
        print("\n  Which preset to delete?")
        p = _pick(presets)
        presets.remove(p)
        _save(data)
        print(f"  🗑  Deleted \"{p['name']}\"")

# ── Run agent ─────────────────────────────────────────────────────────────────

def run_agent():
    data    = load_presets()
    presets = data['presets']
    if not presets:
        print("\n  No presets found. Create one first (option 2).")
        return

    print("\n── Select Preset ──")
    preset = _pick(presets, "Use preset")
    print(f"\n  ✅ Using: \"{preset['name']}\"")

    print("\n  ── Filter settings ──")
    print(f"  Brightness : {preset.get('brightness', 0)}")
    print(f"  Contrast   : {preset.get('contrast', 1)}")
    print(f"  Saturation : {preset.get('saturation', 1)}")
    print(f"  Vignette   : {preset.get('vignette', False)}")
    if preset.get('ticker_text'):
        print(f"  Ticker     : {preset['ticker_text'][:40]}")
    if preset.get('overlay_image'):
        print(f"  Overlay    : {preset['overlay_image']} @ {preset.get('overlay_position','top-right')}")
    print()

    confirm = input("  Start agent with these settings? (y/n): ").strip().lower()
    if confirm != 'y':
        print("  Cancelled.")
        return

    print("\n  🚀 Starting agent...\n")
    from main import job
    job(preset=preset)

# ── Main menu ─────────────────────────────────────────────────────────────────

def main():
    _header()
    print("\n  1. Run Agent   (find & process + upload a video)")
    print("  2. Edit Presets")
    print("  3. Exit")
    choice = input("\n  Choice: ").strip()

    if choice == '1':
        run_agent()
    elif choice == '2':
        preset_editor()
    elif choice == '3':
        sys.exit(0)
    else:
        print("  Invalid choice.")

if __name__ == '__main__':
    main()
