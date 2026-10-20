import os
import json
import tempfile
from pathlib import Path
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseUpload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
import io

BASE_DIR = Path(__file__).resolve().parent


def get_authenticated_service():
    scopes = [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube",  # needed for thumbnail.set
    ]
    client_secrets_file = BASE_DIR / "secrets" / "client_secret.json"
    token_file = BASE_DIR / "secrets" / "token.json"

    creds = None
    if token_file.exists():
        try:
            with open(token_file, 'r', encoding='utf-8') as f:
                token_data = f.read()
            json.loads(token_data)
            creds = Credentials.from_authorized_user_info(json.loads(token_data), scopes)
        except (UnicodeDecodeError, json.JSONDecodeError, Exception) as e:
            print(f"[WARNING] token.json is corrupt or unreadable ({e}).")
            print("[WARNING] Deleting corrupt token and forcing re-authentication...")
            try:
                token_file.unlink()
            except Exception:
                pass
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                print(f"[WARNING] Token refresh failed ({e}). Re-authenticating from scratch...")
                creds = None

        if not creds:
            if not client_secrets_file.exists():
                raise FileNotFoundError(
                    f"client_secret.json not found at {client_secrets_file}. "
                    "Download it from Google Cloud Console and place it in the secrets/ folder."
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                str(client_secrets_file),
                scopes,
                redirect_uri="urn:ietf:wg:oauth:2.0:oob"
            )
            auth_url, _ = flow.authorization_url(prompt="consent")
            print("\n" + "=" * 60)
            print("ACTION REQUIRED: Open this URL in your browser to log in:")
            print("=" * 60)
            print(auth_url)
            print("=" * 60)
            print("After approving, Google will show you a code.")
            print("Copy that code, paste it here, then press Enter.")
            code = input("Enter the authorization code: ").strip()
            flow.fetch_token(code=code)
            creds = flow.credentials

        token_file.parent.mkdir(parents=True, exist_ok=True)
        with open(token_file, 'w', encoding='utf-8') as token:
            token.write(creds.to_json())

    return build('youtube', 'v3', credentials=creds)


def build_upload_metadata(video_info):
    """Build polished title, description and tags for the uploaded video."""
    source_title   = video_info.get("Title", "Untitled").strip()
    source_channel = video_info.get("Channel", "").strip()
    source_url     = video_info.get("URL", "").strip()
    source_desc    = video_info.get("Description", "").strip()
    tags_string    = video_info.get("Tags", "")

    # --- TITLE: first part only (before | or -) + brand ---
    import re as _re
    first_part = _re.split(r'[|\-]', source_title)[0].strip()
    brand_suffix = " | MansofAllah"
    max_first_part = 100 - len(brand_suffix)
    trimmed_first = first_part[:max_first_part].rstrip()
    upload_title = f"{trimmed_first}{brand_suffix}"

    # --- DESCRIPTION ---
    credit_block = (
        f"🤖 AI Generated Islamic Content\n"
        f"🎙️ Original Content by: {source_channel}\n"
        f"🔗 Source Video: {source_url}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "📢 All rights belong to the original creator.\n"
        "This video is shared strictly for educational & Islamic purposes only.\n"
        "No copyright infringement intended.\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
    )
    hashtag_block = (
        "\n\n"
        "#MansofAllah #IslamicSpeech #IslamicStatus #IslamicVideo "
        "#MuslimUmmah #Quran #IslamicReminder #Bayan #MuftiTariqMasood "
        "#IslamicMotivation #DailyIslam #Hadith #Deen #Sunnah #AIGenerated"
    )
    max_orig_desc = 5000 - len(credit_block) - len(hashtag_block) - 10
    orig_desc_trimmed = source_desc[:max_orig_desc] if source_desc else ""
    full_description = credit_block + orig_desc_trimmed + hashtag_block

    # --- TAGS: source tags as-is + brand tags, no Shorts tags ---
    SHORTS_WORDS = {"shorts", "short", "ytshorts", "youtubeshorts"}
    raw_tags = [
        t.strip() for t in tags_string.split(',')
        if t.strip() and t.strip().lower().replace('#', '') not in SHORTS_WORDS
    ]
    brand_tags = [
        "MansofAllah", "Islamic Speech", "Islamic Shorts Content",
        "Muslim Ummah", "Quran Recitation", "Islamic Bayan", "AI Generated Islamic"
    ]
    for bt in brand_tags:
        if bt.lower() not in [t.lower() for t in raw_tags]:
            raw_tags.append(bt)

    final_tags = []
    total_chars = 0
    for tag in raw_tags:
        cost = len(tag) + 1
        if total_chars + cost <= 500:
            final_tags.append(tag)
            total_chars += cost
        else:
            break

    return upload_title, full_description, final_tags


def _generate_blank_thumbnail_bytes():
    """
    Generate a plain black 1280x720 JPEG thumbnail in memory (no Pillow needed).
    A 16:9 thumbnail prevents YouTube from auto-classifying the video as a Short.
    We produce a minimal valid JPEG using raw bytes — no dependencies required.
    """
    try:
        # Try Pillow first (may be installed)
        from PIL import Image
        import io as _io
        img = Image.new('RGB', (1280, 720), color=(10, 10, 10))
        buf = _io.BytesIO()
        img.save(buf, format='JPEG', quality=85)
        return buf.getvalue()
    except ImportError:
        pass

    # Fallback: use FFmpeg to generate a black frame as JPEG
    import subprocess, tempfile, os
    tmp = tempfile.NamedTemporaryFile(suffix='.jpg', delete=False)
    tmp.close()
    try:
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "lavfi", "-i", "color=c=black:s=1280x720:d=1",
                "-frames:v", "1",
                tmp.name
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        with open(tmp.name, 'rb') as f:
            return f.read()
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


def set_blank_thumbnail(youtube, video_id):
    """Upload a blank 1280x720 black thumbnail to mark video as long-form (not Short)."""
    print("[THUMBNAIL] Generating blank 16:9 thumbnail to prevent Short classification...")
    try:
        thumb_bytes = _generate_blank_thumbnail_bytes()
        media = MediaIoBaseUpload(
            io.BytesIO(thumb_bytes),
            mimetype='image/jpeg',
            resumable=False
        )
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=media
        ).execute()
        print("[THUMBNAIL] Blank thumbnail set successfully.")
    except Exception as e:
        print(f"[THUMBNAIL] Warning: Could not set thumbnail: {e}")


def upload_video(video_path, video_info):
    youtube = get_authenticated_service()

    upload_title, full_description, final_tags = build_upload_metadata(video_info)

    print(f"[UPLOAD] Title : {upload_title}")
    print(f"[UPLOAD] Tags  : {len(final_tags)} tags")

    body = {
        'snippet': {
            'title': upload_title,
            'description': full_description,
            'tags': final_tags,
            'categoryId': '22'
        },
        'status': {
            'privacyStatus': 'unlisted',
            'selfDeclaredMadeForKids': False
        }
    }

    print(f"Uploading {video_path} to YouTube as Unlisted...")
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    request = youtube.videos().insert(
        part=",".join(body.keys()),
        body=body,
        media_body=media
    )

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"Uploaded {int(status.progress() * 100)}%")

    video_id = response['id']
    print(f"Upload Complete! Video ID: {video_id}")

    # Set blank 16:9 thumbnail to prevent YouTube treating it as a Short
    set_blank_thumbnail(youtube, video_id)

    return video_id
