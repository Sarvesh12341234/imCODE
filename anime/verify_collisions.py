#!/usr/bin/env python3
"""Download images using Aniwatch API with better title matching"""
import requests
import sqlite3
import time
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

IMAGE_DIR = Path("static/images/anime")
IMAGE_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = 'anime_data.db'

stats = {'downloaded': 0, 'exists': 0, 'failed': 0, 'no_image': 0}
counter_lock = threading.Lock()

ANIWATCH_API = "https://aniwatch-api-v1-0.onrender.com"

def get_all_anime():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT anime_id, anime_title FROM episodes ORDER BY anime_id LIMIT 200")  # Test with 200 first
    anime_list = cursor.fetchall()
    conn.close()
    return anime_list

def to_slug(title):
    """Convert title to slug format"""
    slug = title.lower()
    # Remove special characters and replace spaces with hyphens
    slug = re.sub(r'[^\w\s]', '', slug)
    slug = re.sub(r'\s+', '-', slug)
    slug = re.sub(r'-+', '-', slug)
    return slug.strip('-')

def fetch_aniwatch_image(title):
    """Fetch image URL with multiple title variations"""
    
    # Try different title variations
    variations = [
        title,  # Original
        to_slug(title),  # Slug format
        re.sub(r'\s+\([^)]*\)', '', title),  # Remove (1999) etc
        re.sub(r'[:\-].*$', '', title).strip(),  # Remove subtitle after : or -
    ]
    
    for try_title in set(variations):
        try:
            clean_title = requests.utils.quote(try_title)
            url = f"{ANIWATCH_API}/api/search/{clean_title}/1"
            
            response = requests.get(url, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                results = data.get('searchYour', [])
                if results and len(results) > 0:
                    # Also try to match by title similarity
                    best_match = results[0]
                    for result in results:
                        if title.lower() in result.get('name', '').lower():
                            best_match = result
                            break
                    
                    image_url = best_match.get('img')
                    if image_url:
                        return image_url
        except:
            pass
        
        time.sleep(0.1)  # Small delay between attempts
    
    return None

def download_image(url, filepath):
    try:
        response = requests.get(url, timeout=30)
        if response.status_code == 200:
            with open(filepath, 'wb') as f:
                f.write(response.content)
            return True
    except:
        pass
    return False

def process_anime(anime_id, title):
    image_path = IMAGE_DIR / f"{anime_id}.jpg"
    
    if image_path.exists():
        with counter_lock:
            stats['exists'] += 1
        return
    
    print(f"Searching: {title[:50]}")
    image_url = fetch_aniwatch_image(title)
    
    if image_url:
        success = download_image(image_url, image_path)
        if success:
            with counter_lock:
                stats['downloaded'] += 1
            print(f"✓ [{stats['downloaded']}] {title[:50]}")
        else:
            with counter_lock:
                stats['failed'] += 1
            print(f"✗ Failed: {title[:50]}")
    else:
        with counter_lock:
            stats['no_image'] += 1
        print(f"⚠ No image: {title[:50]}")

def main():
    anime_list = get_all_anime()
    total = len(anime_list)
    print(f"Found {total} anime to process (TEST MODE - FIRST 200)")
    print("="*60)
    
    start_time = time.time()
    processed = 0
    
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {}
        for anime_id, title in anime_list:
            future = executor.submit(process_anime, anime_id, title)
            futures[future] = (anime_id, title)
        
        for future in as_completed(futures):
            processed += 1
            if processed % 20 == 0:
                elapsed = time.time() - start_time
                print(f"\n📊 Progress: {processed}/{total} ({processed/total*100:.1f}%) - {elapsed:.1f}s")
                print(f"   Downloaded: {stats['downloaded']}, No image: {stats['no_image']}\n")
    
    total_time = time.time() - start_time
    print("\n" + "="*60)
    print("DOWNLOAD COMPLETE!")
    print("="*60)
    print(f"   Downloaded: {stats['downloaded']}")
    print(f"   No image: {stats['no_image']}")
    print(f"   Time: {total_time:.1f}s")
    print("="*60)

if __name__ == "__main__":
    main()