#!/usr/bin/env python3
"""
Convert server_data_fixed.json to anime_data.db SQLite database
"""

import json
import sqlite3
import sys
from pathlib import Path
from collections import defaultdict
from datetime import datetime

JSON_FILE = r"C:\Users\Sinjita\Desktop\anime\server_data_fixed.json"
DB_PATH = r"C:\Users\Sinjita\Desktop\anime\anime_data.db"

def setup_database(db_path):
    """Create database tables"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Create anime_metadata table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS anime_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            anime_id TEXT UNIQUE,
            anime_title TEXT,
            episode_count INTEGER,
            collision_group TEXT,
            was_collision_choice INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Create episodes table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS episodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            anime_id TEXT,
            anime_title TEXT,
            episode_number TEXT,
            episode_id TEXT UNIQUE,
            servers TEXT,
            status TEXT,
            timestamp TEXT
        )
    ''')
    
    # Create indexes
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_episodes_anime_id ON episodes(anime_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_episodes_status ON episodes(status)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_episodes_episode_id ON episodes(episode_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_metadata_anime_id ON anime_metadata(anime_id)')
    
    conn.commit()
    conn.close()
    print("✅ Database tables created")

def load_json(json_file):
    """Load JSON file"""
    print(f"📂 Loading JSON from {json_file}...")
    
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        print(f"✅ Loaded JSON - Total episodes: {data.get('total_episodes', 0)}")
        return data
    except Exception as e:
        print(f"❌ Error loading JSON: {e}")
        sys.exit(1)

def convert_to_db(json_data, db_path):
    """Convert JSON data to SQLite database"""
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    episodes = json_data.get('episodes', {})
    anime_stats = defaultdict(lambda: {'count': 0, 'title': ''})
    
    print(f"📝 Processing {len(episodes)} episodes...")
    
    # First pass: collect anime stats
    for ep_key, ep_data in episodes.items():
        anime_id = str(ep_data.get('anime_id', ''))
        anime_title = ep_data.get('anime_title', 'Unknown')
        
        if anime_id:
            anime_stats[anime_id]['count'] += 1
            anime_stats[anime_id]['title'] = anime_title
    
    print(f"📊 Found {len(anime_stats)} unique anime")
    
    # Insert anime metadata
    print("💾 Inserting anime metadata...")
    inserted_anime = 0
    for anime_id, stats in anime_stats.items():
        try:
            cursor.execute('''
                INSERT OR REPLACE INTO anime_metadata 
                (anime_id, anime_title, episode_count, created_at)
                VALUES (?, ?, ?, ?)
            ''', (anime_id, stats['title'], stats['count'], datetime.now().isoformat()))
            inserted_anime += 1
        except Exception as e:
            print(f"  ⚠️ Error inserting anime {anime_id}: {e}")
    
    conn.commit()
    print(f"✅ Inserted {inserted_anime} anime entries")
    
    # Insert episodes
    print("💾 Inserting episodes...")
    inserted_episodes = 0
    failed_episodes = 0
    
    for i, (ep_key, ep_data) in enumerate(episodes.items()):
        try:
            anime_id = str(ep_data.get('anime_id', ''))
            anime_title = ep_data.get('anime_title', 'Unknown')
            episode_number = str(ep_data.get('episode_number', '0'))
            episode_id = str(ep_data.get('episode_id', ''))
            servers_json = json.dumps(ep_data.get('servers', {}))
            status = ep_data.get('status', 'success')
            timestamp = ep_data.get('timestamp', datetime.now().isoformat())
            
            cursor.execute('''
                INSERT INTO episodes
                (anime_id, anime_title, episode_number, episode_id, servers, status, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (anime_id, anime_title, episode_number, episode_id, servers_json, status, timestamp))
            
            inserted_episodes += 1
            
            # Progress indicator
            if (i + 1) % 10000 == 0:
                print(f"  Processed {i + 1}/{len(episodes)} episodes...")
        
        except Exception as e:
            failed_episodes += 1
            if failed_episodes <= 5:  # Only print first 5 errors
                print(f"  ⚠️ Error inserting episode {ep_key}: {e}")
    
    conn.commit()
    print(f"✅ Inserted {inserted_episodes} episodes")
    if failed_episodes > 0:
        print(f"⚠️ Failed to insert {failed_episodes} episodes")
    
    conn.close()

def verify_db(db_path):
    """Verify database contents"""
    print("\n📊 Database Verification:")
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Count anime
    cursor.execute('SELECT COUNT(*) FROM anime_metadata')
    anime_count = cursor.fetchone()[0]
    print(f"  Anime entries: {anime_count}")
    
    # Count episodes
    cursor.execute('SELECT COUNT(*) FROM episodes')
    episode_count = cursor.fetchone()[0]
    print(f"  Episode entries: {episode_count}")
    
    # Count by status
    cursor.execute('SELECT status, COUNT(*) as count FROM episodes GROUP BY status')
    statuses = cursor.fetchall()
    for status, count in statuses:
        print(f"    - {status}: {count}")
    
    # Sample anime
    cursor.execute('SELECT anime_title, COUNT(*) as ep_count FROM episodes GROUP BY anime_id ORDER BY ep_count DESC LIMIT 5')
    print(f"\n  Top 5 anime by episode count:")
    for title, count in cursor.fetchall():
        print(f"    • {title}: {count} episodes")
    
    conn.close()

def main():
    print("="*70)
    print("JSON to SQLite Database Converter")
    print("="*70)
    
    # Check if files exist
    if not Path(JSON_FILE).exists():
        print(f"❌ JSON file not found: {JSON_FILE}")
        sys.exit(1)
    
    # Backup existing database if it exists
    if Path(DB_PATH).exists():
        backup_path = DB_PATH.replace('.db', '_backup.db')
        import shutil
        try:
            shutil.copy2(DB_PATH, backup_path)
            print(f"💾 Backed up existing database to {backup_path}")
        except Exception as e:
            print(f"⚠️ Could not backup database: {e}")
    
    # Setup database
    setup_database(DB_PATH)
    
    # Load JSON
    json_data = load_json(JSON_FILE)
    
    # Convert to database
    convert_to_db(json_data, DB_PATH)
    
    # Verify
    verify_db(DB_PATH)
    
    print("\n" + "="*70)
    print("✅ Conversion complete!")
    print(f"📁 Database saved to: {DB_PATH}")
    print("="*70)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
