import json
import re
from pathlib import Path
from googleapiclient.discovery import build

BASE_DIR = Path(__file__).resolve().parent

with open(BASE_DIR / 'config.json', 'r', encoding='utf-8') as f:
    config = json.load(f)

youtube = build('youtube', 'v3', developerKey=config['api_keys']['youtube'])

def parse_duration(duration_str):
    """Converts ISO 8601 duration (PT#H#M#S) to seconds."""
    match = re.match(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', duration_str)
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds

def find_new_high_performing_videos(processed_urls):
    search_response = youtube.search().list(
        q=config['youtube_channel_query'],
        type="channel",
        part="id",
        maxResults=1
    ).execute()
    
    if not search_response.get('items'):
        print("Could not find channel.")
        return []
    
    channel_id = search_response['items'][0]['id']['channelId']
    
    videos_response = youtube.search().list(
        channelId=channel_id,
        part="id",
        order="date",
        maxResults=15,
        type="video"
    ).execute()
    
    video_ids = [item['id']['videoId'] for item in videos_response.get('items', [])]
    if not video_ids:
        return []
        
    stats_response = youtube.videos().list(
        id=','.join(video_ids),
        part='snippet,statistics,contentDetails'
    ).execute()
    
    selected = []
    min_views = config['thresholds']['min_views']
    min_likes = config['thresholds']['min_likes']
    max_sec = config['processing'].get('max_duration_minutes', 30) * 60
    
    for item in stats_response['items']:
        vid = item['id']
        url = f"https://www.youtube.com/watch?v={vid}"
        duration_sec = parse_duration(item['contentDetails'].get('duration', ''))
        
        if url in processed_urls:
            continue
            
        if duration_sec > max_sec:
            print(f"Skipping video {vid}: Duration {duration_sec}s exceeds limit.")
            continue
            
        views = int(item['statistics'].get('viewCount', 0))
        likes = int(item['statistics'].get('likeCount', 0))
        
        if views >= min_views and likes >= min_likes:
            tags = item['snippet'].get('tags', [])
            selected.append({
                'id': vid,
                'URL': url,
                'Title': item['snippet']['title'],
                'Description': item['snippet'].get('description', ''),
                'Tags': ",".join(tags),
                'Views': views,
                'Likes': likes,
                'Published Date': item['snippet']['publishedAt'][:10],
                'Channel': item['snippet'].get('channelTitle', ''),
                'Thumbnail': item['snippet']['thumbnails'].get('high', {}).get('url', '')
            })
    return selected
