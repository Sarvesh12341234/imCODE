#!/usr/bin/env python3
import sys
import os

# FORCE UNBUFFERED OUTPUT - MUST BE FIRST!
sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)
os.environ['PYTHONUNBUFFERED'] = '1'

# Alternative for older Python versions:
# sys.stdout = os.fdopen(sys.stdout.fileno(), 'w', buffering=1)
# sys.stderr = os.fdopen(sys.stderr.fileno(), 'w', buffering=1)

import io
import signal
import time
import json
import sqlite3
import requests
from bs4 import BeautifulSoup
import re
from datetime import datetime
from typing import Dict, List, Optional, Set
import shutil
import select
import threading
import queue

# IMMEDIATELY flush and print to make sure this works
print("[START] Script initialization starting...", flush=True)

# Fix Windows console encoding
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace', line_buffering=True)
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace', line_buffering=True)
os.environ['PYTHONIOENCODING'] = 'utf-8'

print("[START] Encoding configured", flush=True)

def safe_print(*args, **kwargs):
    """Print that won't break - ALWAYS FLUSH"""
    try:
        # Force flush on every print
        print(*args, **kwargs, flush=True)
    except:
        pass

print("[START] safe_print defined", flush=True)

def signal_handler(sig, frame):
    """Handle signals gracefully"""
    safe_print("\n[INFO] Received signal to exit")
    sys.stdout.flush()
    sys.exit(0)

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

print("[START] Signal handlers configured", flush=True)

# Core imports needed for updater
import requests
from bs4 import BeautifulSoup
import json
import os
import sqlite3
import time
import re
from datetime import datetime
from typing import Dict, List, Optional, Set
import shutil

print("[START] All core imports completed successfully", flush=True)

# File paths
DB_PATH = r"C:\Users\Sinjita\Desktop\anime\anime_data.db"
BACKUP_DB = r"C:\Users\Sinjita\Desktop\anime\anime_data_backup.db"

class EnhancedAnimeUpdater:
    """Enhanced updater that handles new episodes and servers"""
    
    def __init__(self):
        self.base_url = "https://9animetv.to"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'application/json, text/html, */*',
            'Referer': 'https://9animetv.to/',
            'X-Requested-With': 'XMLHttpRequest'
        }
        self.server_data = {"episodes": {}}
        self.anime_data = {"animes": {}}
        self.anime_by_slug = {}
        self.anime_by_id = {}
        self.debug = False
        
        # Statistics
        self.stats = {
            'new_episodes': 0,
            'new_servers': 0,
            'updated_episodes': 0,
            'failed_episodes': 0,
            'anime_checked': 0
        }
    
    def debug_print(self, msg):
        if self.debug:
            safe_print(f"   🔍 {msg}")
    
    def setup_database(self):
        """Initialize database tables if they don't exist (matching existing schema)"""
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            
            # Create anime_metadata table (matches existing schema)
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
            
            # Create episodes table (matches existing schema)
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
            
            # Create indexes for better performance
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_episodes_anime_id ON episodes(anime_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_episodes_status ON episodes(status)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_episodes_episode_id ON episodes(episode_id)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_metadata_anime_id ON anime_metadata(anime_id)')
            
            conn.commit()
            conn.close()
            
            safe_print("✅ Database setup completed successfully")
            return True
            
        except Exception as e:
            safe_print(f"❌ Failed to setup database: {e}")
            return False
    
    def load_data(self):
        """Load existing data from database"""
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            
            # Load anime from anime_metadata table
            c.execute('SELECT anime_id, anime_title, episode_count FROM anime_metadata')
            anime_rows = c.fetchall()
            for anime_id, title, episode_count in anime_rows:
                self.anime_by_id[str(anime_id)] = {
                    'id': anime_id,
                    'title': title,
                    'episode_count': episode_count
                }
                self.anime_data['animes'][str(anime_id)] = {
                    'title': title,
                    'episode_count': episode_count,
                    'total_episodes': episode_count
                }
            
            # Load episodes
            c.execute('SELECT episode_id, anime_id, anime_title, episode_number, servers, status, timestamp FROM episodes')
            episode_rows = c.fetchall()
            for episode_id, anime_id, anime_title, episode_number, servers_json, status, timestamp in episode_rows:
                episode_key = f"{anime_id}_{episode_number}"
                try:
                    servers = json.loads(servers_json) if servers_json else {}
                except:
                    servers = {}
                    
                self.server_data['episodes'][episode_key] = {
                    'anime_id': anime_id,
                    'anime_title': anime_title,
                    'episode_number': episode_number,
                    'episode_id': episode_id,
                    'servers': servers,
                    'status': status,
                    'timestamp': timestamp
                }
            
            conn.close()
            print(f"✅ Loaded {len(self.anime_by_id):,} anime from database")
            print(f"✅ Loaded {len(self.server_data.get('episodes', {})):,} episodes from database")
        except Exception as e:
            print(f"⚠️  Error loading database: {e}")
            self.anime_by_id = {}
            self.anime_data = {"animes": {}}
            self.server_data = {"episodes": {}}
    
    def save_data(self):
        """Save data to database"""
        try:
            # Backup existing database
            if os.path.exists(DB_PATH):
                try:
                    shutil.copy2(DB_PATH, BACKUP_DB)
                    safe_print(f"💾 Backed up database to {BACKUP_DB}")
                except:
                    pass
            
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            
            # Update anime metadata
            for anime_id, anime_info in self.anime_data.get('animes', {}).items():
                c.execute('''INSERT OR REPLACE INTO anime_metadata (anime_id, anime_title, episode_count, created_at)
                            VALUES (?, ?, ?, ?)''',
                         (anime_id, anime_info.get('title', ''), 
                          anime_info.get('episode_count', 0),
                          datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
            
            # Update episodes - episode_id is UNIQUE, so INSERT OR REPLACE won't duplicate
            for episode_key, episode_data in self.server_data.get('episodes', {}).items():
                try:
                    c.execute('''INSERT OR REPLACE INTO episodes 
                                (anime_id, anime_title, episode_number, episode_id, servers, status, timestamp)
                                VALUES (?, ?, ?, ?, ?, ?, ?)''',
                             (episode_data.get('anime_id'),
                              episode_data.get('anime_title'),
                              episode_data.get('episode_number'),
                              episode_data.get('episode_id'),
                              json.dumps(episode_data.get('servers', {})),
                              episode_data.get('status', 'success'),
                              episode_data.get('timestamp', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))))
                except sqlite3.IntegrityError:
                    # episode_id already exists - update it instead
                    c.execute('''UPDATE episodes SET 
                                anime_id = ?, anime_title = ?, episode_number = ?, 
                                servers = ?, status = ?, timestamp = ?
                                WHERE episode_id = ?''',
                             (episode_data.get('anime_id'),
                              episode_data.get('anime_title'),
                              episode_data.get('episode_number'),
                              json.dumps(episode_data.get('servers', {})),
                              episode_data.get('status', 'success'),
                              episode_data.get('timestamp', datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
                              episode_data.get('episode_id')))
            
            conn.commit()
            
            # Count current data
            c.execute('SELECT COUNT(*) FROM anime_metadata')
            anime_count = c.fetchone()[0]
            c.execute('SELECT COUNT(*) FROM episodes')
            episode_count = c.fetchone()[0]
            
            conn.close()
            
            safe_print(f"💾 Saved to database - New episodes: {self.stats['new_episodes']}, New servers: {self.stats['new_servers']}")
            safe_print(f"✅ Total: {anime_count:,} anime, {episode_count:,} episodes")
        except Exception as e:
            safe_print(f"❌ Error saving to database: {e}")
    
    def get_episode_list(self, anime_id: str) -> Optional[List[Dict]]:
        """Get episode list for an anime"""
        url = f"{self.base_url}/ajax/episode/list/{anime_id}"
        
        try:
            response = requests.get(url, headers=self.headers, timeout=15)
            if response.status_code == 200:
                data = response.json()
                html = data.get('html', '')
                
                if html:
                    soup = BeautifulSoup(html, 'lxml')
                    episodes = []
                    
                    for link in soup.select('a.ep-item'):
                        ep_num = link.get('data-number')
                        ep_id = link.get('data-id')
                        
                        if ep_num and ep_id:
                            episodes.append({
                                'number': str(ep_num),
                                'id': str(ep_id),
                                'title': link.get('title', '')
                            })
                    
                    episodes.sort(key=lambda x: int(x['number']) if x['number'].isdigit() else 0)
                    return episodes
        except Exception as e:
            print(f"   ❌ Error getting episodes: {e}")
        
        return None
    
    def get_episode_servers(self, episode_id: str) -> Optional[Dict]:
        """Get server data for an episode"""
        url = f"{self.base_url}/ajax/episode/servers?episodeId={episode_id}"
        
        try:
            response = requests.get(url, headers=self.headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                html = data.get('html', '')
                
                if html:
                    soup = BeautifulSoup(html, 'lxml')
                    servers = {'sub': [], 'dub': [], 'raw': []}
                    
                    for item in soup.select('.server-item'):
                        data_type = item.get('data-type')
                        data_id = item.get('data-id')
                        server_id = item.get('data-server-id')
                        name_elem = item.select_one('.btn')
                        name = name_elem.get_text(strip=True) if name_elem else 'Unknown'
                        
                        if data_type and data_id:
                            server_info = {
                                'data_id': data_id,
                                'server_id': server_id,
                                'name': name
                            }
                            
                            if data_type == 'sub':
                                servers['sub'].append(server_info)
                            elif data_type == 'dub':
                                servers['dub'].append(server_info)
                            elif data_type == 'raw':
                                servers['raw'].append(server_info)
                    
                    return servers
        except Exception as e:
            print(f"   ❌ Error getting servers: {e}")
        
        return None
    
    def get_embed_link(self, data_id: str) -> Optional[str]:
        """Get embed link from data_id"""
        url = f"{self.base_url}/ajax/episode/sources?id={data_id}"
        
        try:
            response = requests.get(url, headers=self.headers, timeout=8)
            if response.status_code == 200:
                data = response.json()
                return data.get('link')
        except:
            pass
        return None
    
    def check_video_alive(self, embed_url: str) -> bool:
        """Check if video is playable"""
        if not embed_url:
            return False
        
        try:
            debug_url = embed_url + ('&_debug=true' if '?' in embed_url else '?_debug=true')
            response = requests.get(debug_url, headers=self.headers, timeout=10)
            
            if response.status_code == 200:
                html = response.text
                if 'File not found' in html or 'cannot be played' in html or 'We\'re Sorry' in html:
                    return False
                return True
        except:
            pass
        return False
    
    def update_anime(self, anime_id: str, title: str = None, force_update: bool = False):
        """Update an existing anime - check for new episodes and servers"""
        
        print(f"\n📺 Updating: {title or anime_id}")
        
        # Get current episodes from website
        current_episodes = self.get_episode_list(anime_id)
        if not current_episodes:
            print(f"   ⚠️ Could not fetch episodes")
            return False
        
        print(f"   Website has {len(current_episodes)} episodes")
        
        # Get stored episodes
        stored_episodes = {}
        for key, ep_data in self.server_data.get('episodes', {}).items():
            if ep_data.get('anime_id') == anime_id:
                stored_episodes[ep_data['episode_number']] = ep_data
        
        print(f"   Stored {len(stored_episodes)} episodes")
        
        # Check for new episodes
        new_episodes = []
        for ep in current_episodes:
            if ep['number'] not in stored_episodes:
                new_episodes.append(ep)
        
        if new_episodes:
            print(f"   🆕 Found {len(new_episodes)} new episodes!")
            for ep in new_episodes[:5]:
                print(f"      Episode {ep['number']} (ID: {ep['id']})")
        
        # Process each episode
        updated_count = 0
        new_servers_count = 0
        
        # Process new episodes first
        for ep in new_episodes:
            print(f"\n   📺 Adding new episode {ep['number']}")
            servers = self.get_episode_servers(ep['id'])
            
            if servers and (servers.get('sub') or servers.get('dub') or servers.get('raw')):
                working_servers = {'sub': [], 'dub': [], 'raw': []}
                
                # Check each server type
                for server_type in ['sub', 'dub', 'raw']:
                    for server in servers.get(server_type, []):
                        embed_url = self.get_embed_link(server['data_id'])
                        if embed_url and self.check_video_alive(embed_url):
                            working_servers[server_type].append(server)
                
                if working_servers['sub'] or working_servers['dub'] or working_servers['raw']:
                    episode_key = f"{anime_id}_{ep['number']}"
                    self.server_data['episodes'][episode_key] = {
                        'anime_id': anime_id,
                        'anime_title': title or stored_episodes.get(ep['number'], {}).get('anime_title', 'Unknown'),
                        'episode_number': ep['number'],
                        'episode_id': ep['id'],
                        'title': f"Episode {ep['number']}",
                        'servers': working_servers,
                        'status': 'success',
                        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    }
                    updated_count += 1
                    self.stats['new_episodes'] += 1
                    print(f"      ✅ Added with {len(working_servers['sub'])} SUB, {len(working_servers['dub'])} DUB, {len(working_servers['raw'])} RAW")
                else:
                    print(f"      ❌ No working servers")
            else:
                print(f"      ❌ No servers found")
            
            time.sleep(0.2)
        
        # Update existing episodes (check for new servers)
        if force_update:
            print(f"\n   🔄 Checking existing episodes for new servers...")
            for ep_num, stored_ep in stored_episodes.items():
                # Find matching episode in current list
                current_ep = next((e for e in current_episodes if e['number'] == ep_num), None)
                if not current_ep:
                    continue
                
                # Get current servers from website
                current_servers = self.get_episode_servers(current_ep['id'])
                if not current_servers:
                    continue
                
                # Check for new servers
                stored_servers = stored_ep.get('servers', {})
                needs_update = False
                
                for server_type in ['sub', 'dub', 'raw']:
                    new_server_ids = set()
                    for server in current_servers.get(server_type, []):
                        new_server_ids.add(server['data_id'])
                    
                    stored_server_ids = set()
                    for server in stored_servers.get(server_type, []):
                        stored_server_ids.add(server['data_id'])
                    
                    if new_server_ids - stored_server_ids:
                        needs_update = True
                        new_servers_count += len(new_server_ids - stored_server_ids)
                
                if needs_update:
                    print(f"      Episode {ep_num} has new servers!")
                    # Update with new servers
                    working_servers = {'sub': [], 'dub': [], 'raw': []}
                    
                    for server_type in ['sub', 'dub', 'raw']:
                        for server in current_servers.get(server_type, []):
                            embed_url = self.get_embed_link(server['data_id'])
                            if embed_url and self.check_video_alive(embed_url):
                                working_servers[server_type].append(server)
                    
                    episode_key = f"{anime_id}_{ep_num}"
                    if episode_key in self.server_data['episodes']:
                        self.server_data['episodes'][episode_key]['servers'] = working_servers
                        self.server_data['episodes'][episode_key]['timestamp'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                        updated_count += 1
                        self.stats['new_servers'] += new_servers_count
                
                time.sleep(0.1)
        
        # Update anime metadata
        if anime_id in self.anime_data['animes']:
            self.anime_data['animes'][anime_id]['episode_count'] = len(stored_episodes) + updated_count
            self.anime_data['animes'][anime_id]['total_episodes'] = len(current_episodes)
            self.anime_data['animes'][anime_id]['last_updated'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        else:
            # Add anime if not exists
            self.anime_data['animes'][anime_id] = {
                'title': title or f"Anime {anime_id}",
                'episode_count': len(stored_episodes) + updated_count,
                'total_episodes': len(current_episodes),
                'last_updated': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
            self.anime_by_id[anime_id] = {
                'id': anime_id,
                'title': title or f"Anime {anime_id}",
                'episode_count': len(stored_episodes) + updated_count
            }
        
        print(f"\n   ✅ Updated: {updated_count} episodes changed")
        return updated_count > 0
    
    def add_anime(self, anime_id: str, title: str, image_url: str = None):
        """Add new anime to database"""
        if anime_id in self.anime_data['animes']:
            print(f"⚠️ Anime {title} already exists")
            return False
        
        print(f"\n➕ Adding new anime: {title} (ID: {anime_id})")
        
        # Fetch episodes
        current_episodes = self.get_episode_list(anime_id)
        if not current_episodes:
            print(f"   ❌ Could not fetch episodes")
            return False
        
        print(f"   Found {len(current_episodes)} episodes")
        
        # Add to anime_data
        self.anime_data['animes'][anime_id] = {
            'title': title,
            'image_url': image_url,
            'episode_count': 0,
            'total_episodes': len(current_episodes),
            'last_updated': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        
        self.anime_by_id[anime_id] = {
            'id': anime_id,
            'title': title,
            'image_url': image_url
        }
        
        # Add episodes
        added_count = 0
        for ep in current_episodes[:10]:  # Add first 10 episodes initially
            servers = self.get_episode_servers(ep['id'])
            if servers:
                working_servers = {'sub': [], 'dub': [], 'raw': []}
                
                for server_type in ['sub', 'dub', 'raw']:
                    for server in servers.get(server_type, []):
                        embed_url = self.get_embed_link(server['data_id'])
                        if embed_url and self.check_video_alive(embed_url):
                            working_servers[server_type].append(server)
                
                if working_servers['sub'] or working_servers['dub'] or working_servers['raw']:
                    episode_key = f"{anime_id}_{ep['number']}"
                    self.server_data['episodes'][episode_key] = {
                        'anime_id': anime_id,
                        'anime_title': title,
                        'episode_number': ep['number'],
                        'episode_id': ep['id'],
                        'title': f"Episode {ep['number']}",
                        'servers': working_servers,
                        'status': 'success',
                        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    }
                    added_count += 1
                    self.stats['new_episodes'] += 1
                    print(f"   ✅ Added episode {ep['number']}")
            
            time.sleep(0.2)
        
        self.anime_data['animes'][anime_id]['episode_count'] = added_count
        print(f"\n   ✅ Added {added_count}/{len(current_episodes)} episodes")
        return True
    
    def update_all_anime(self, limit: int = None):
        """Update all anime in database"""
        
        anime_list = list(self.anime_data.get('animes', {}).items())
        total = len(anime_list)
        
        if limit:
            anime_list = anime_list[:limit]
            total = limit
        
        print(f"\n🔄 Updating {len(anime_list)}/{total} anime...")
        
        for i, (anime_id, anime) in enumerate(anime_list, 1):
            print(f"\n[{i}/{len(anime_list)}] {anime['title']}")
            self.stats['anime_checked'] += 1
            
            try:
                self.update_anime(anime_id, anime['title'])
                time.sleep(0.5)  # Delay between anime
                
                # Save every 10 anime
                if i % 10 == 0:
                    self.save_data()
            except Exception as e:
                print(f"   ❌ Error: {e}")
        
        self.save_data()
        
        print("\n" + "="*70)
        print("📊 UPDATE SUMMARY")
        print("="*70)
        print(f"   Anime checked: {self.stats['anime_checked']}")
        print(f"   New episodes: {self.stats['new_episodes']}")
        print(f"   New servers: {self.stats['new_servers']}")
        print("="*70)
    
    def update_recently_updated(self, max_pages: int = 5):
        """Update recently updated anime (most likely to have new content)"""
        
        print("\n🔍 Fetching recently updated anime...")
        
        url = f"{self.base_url}/recently-updated"
        all_anime = []
        
        for page in range(1, max_pages + 1):
            page_url = f"{url}?page={page}" if page > 1 else url
            print(f"   Page {page}/{max_pages}...", end=" ")
            
            try:
                response = requests.get(page_url, headers=self.headers, timeout=15)
                if response.status_code == 200:
                    soup = BeautifulSoup(response.text, 'lxml')
                    items = soup.select('.flw-item')
                    
                    for item in items:
                        anime_id = item.get('data-id')
                        link_elem = item.select_one('.film-name a')
                        title = link_elem.get('title', '') if link_elem else ''
                        
                        if anime_id:
                            all_anime.append({
                                'id': anime_id,
                                'title': title
                            })
                    
                    print(f"✅ Found {len(items)} anime")
                else:
                    print(f"❌ Failed")
            except Exception as e:
                print(f"❌ Error: {e}")
            
            time.sleep(0.3)
        
        # Remove duplicates
        seen = set()
        unique_anime = []
        for anime in all_anime:
            if anime['id'] not in seen:
                seen.add(anime['id'])
                unique_anime.append(anime)
        
        print(f"\n📊 Found {len(unique_anime)} unique recently updated anime")
        
        # Update each anime
        for i, anime in enumerate(unique_anime, 1):
            print(f"\n[{i}/{len(unique_anime)}] {anime['title']}")
            if anime['id'] in self.anime_by_id:
                self.update_anime(anime['id'], anime['title'])
            else:
                print(f"   ⚠️ Not in database, adding...")
                self.add_anime(anime['id'], anime['title'])
            
            time.sleep(0.5)
            
            if i % 10 == 0:
                self.save_data()
        
        self.save_data()
    
    def get_all_episodes_for_anime(self, anime_id: str) -> List[Dict]:
        """Get all episodes for a specific anime"""
        episodes = []
        for key, ep in self.server_data.get('episodes', {}).items():
            if ep.get('anime_id') == anime_id:
                episodes.append(ep)
        
        # Sort by episode number
        episodes.sort(key=lambda x: int(x.get('episode_number', 0)) if x.get('episode_number', '0').isdigit() else 0)
        return episodes


def main():
    safe_print("\n" + "="*80)
    safe_print("[MOVIE] ENHANCED ANIME UPDATER - Handles New Episodes & Servers")
    safe_print("="*80)
    
    updater = EnhancedAnimeUpdater()
    
    # Setup database tables
    updater.setup_database()
    
    # Load existing data
    try:
        updater.load_data()
    except Exception as e:
        safe_print(f"[ERROR] Failed to load data: {e}")
        safe_print("[INFO] Continuing without loaded data")
    
    # Check if running in interactive mode (has a real terminal)
    is_interactive = sys.stdin.isatty()
    
    if not is_interactive:
        # NON-INTERACTIVE MODE - Waiting for commands from Flask
        safe_print("\n[INFO] Running in server-controlled mode")
        safe_print("[INFO] Ready to receive commands...")
        safe_print("[INFO] Available commands: 1,2,3,4,5,6, exit")
        safe_print("="*80)
        sys.stdout.flush()
        
        # Send an initial prompt to show it's ready
        safe_print("\n[READY] Waiting for commands...")
        sys.stdout.flush()
        
        # Use a thread to read input instead of select
        input_queue = queue.Queue()
        
        def read_input():
            """Read input from stdin in a separate thread"""
            try:
                while True:
                    try:
                        line = sys.stdin.readline()
                        if line:
                            input_queue.put(line.strip())
                        else:
                            # Empty line - don't exit, just wait a bit and retry
                            time.sleep(0.1)
                    except EOFError:
                        # End of file - don't exit, just wait
                        time.sleep(0.1)
            except Exception as e:
                safe_print(f"\n[ERROR] Input thread error: {e}")
                sys.stdout.flush()
        
        # Start input reading thread
        input_thread = threading.Thread(target=read_input, daemon=True)
        input_thread.start()
        
        # Main loop
        while True:
            try:
                # Check for input without blocking
                try:
                    choice = input_queue.get(timeout=0.5)
                except queue.Empty:
                    # No input, continue waiting
                    continue
                
                # Skip empty commands
                if not choice:
                    continue
                    
                safe_print(f"\n[EXEC] Received command: {choice}")
                sys.stdout.flush()
                
                if choice == '1':
                    safe_print("\n[EXEC] Starting full database update in background...")
                    sys.stdout.flush()
                    
                    # Run in background thread
                    def run_update():
                        try:
                            updater.update_all_anime()
                            safe_print("\n[EXEC] Full update complete!")
                        except Exception as e:
                            safe_print(f"\n[ERROR] Update failed: {e}")
                        finally:
                            safe_print("\n[READY] Waiting for next command...")
                            sys.stdout.flush()
                    
                    update_thread = threading.Thread(target=run_update, daemon=True)
                    update_thread.start()
                    
                elif choice == '2':
                    safe_print("\n[EXEC] Starting recent updates in background...")
                    sys.stdout.flush()
                    
                    # Run in background thread
                    def run_recent():
                        try:
                            updater.update_recently_updated()
                            safe_print("\n[EXEC] Recent update complete!")
                        except Exception as e:
                            safe_print(f"\n[ERROR] Update failed: {e}")
                        finally:
                            safe_print("\n[READY] Waiting for next command...")
                            sys.stdout.flush()
                    
                    recent_thread = threading.Thread(target=run_recent, daemon=True)
                    recent_thread.start()
                    sys.stdout.flush()
                    
                elif choice == '3':
                    safe_print("\n[EXEC] Update specific anime mode...")
                    sys.stdout.flush()
                    safe_print("[INPUT] Enter anime ID: ")
                    sys.stdout.flush()
                    
                    # Wait for anime_id
                    anime_id = None
                    while anime_id is None:
                        try:
                            anime_id = input_queue.get(timeout=5)
                        except queue.Empty:
                            safe_print("[INPUT] Timeout waiting for anime ID")
                            sys.stdout.flush()
                            break
                    
                    if anime_id:
                        safe_print("[INPUT] Enter title (optional, press Enter to skip): ")
                        sys.stdout.flush()
                        
                        title = None
                        try:
                            title = input_queue.get(timeout=10)
                        except queue.Empty:
                            title = ""
                        
                        safe_print("[INPUT] Force update? (y/n): ")
                        sys.stdout.flush()
                        
                        force = False
                        try:
                            force_input = input_queue.get(timeout=10)
                            force = force_input.lower() == 'y'
                        except queue.Empty:
                            pass
                        
                        updater.update_anime(anime_id, title if title else None, force)
                        updater.save_data()
                        safe_print("[EXEC] Update complete!")
                    safe_print("\n[READY] Waiting for next command...")
                    sys.stdout.flush()
                    
                elif choice == '4':
                    safe_print("\n[EXEC] Add new anime mode...")
                    sys.stdout.flush()
                    safe_print("[INPUT] Enter anime ID: ")
                    sys.stdout.flush()
                    
                    anime_id = None
                    while anime_id is None:
                        try:
                            anime_id = input_queue.get(timeout=5)
                        except queue.Empty:
                            safe_print("[INPUT] Timeout waiting for anime ID")
                            sys.stdout.flush()
                            break
                    
                    if anime_id:
                        safe_print("[INPUT] Enter anime title: ")
                        sys.stdout.flush()
                        
                        title = None
                        try:
                            title = input_queue.get(timeout=10)
                        except queue.Empty:
                            title = ""
                        
                        if anime_id and title:
                            updater.add_anime(anime_id, title)
                            updater.save_data()
                            safe_print("[EXEC] Anime added!")
                    safe_print("\n[READY] Waiting for next command...")
                    sys.stdout.flush()
                    
                elif choice == '5':
                    safe_print("\n[EXEC] Showing stats...")
                    show_stats(updater)
                    safe_print("\n[READY] Waiting for next command...")
                    sys.stdout.flush()
                    
                elif choice == '6':
                    safe_print("\n[EXEC] Search episodes mode...")
                    sys.stdout.flush()
                    safe_print("[INPUT] Enter anime ID: ")
                    sys.stdout.flush()
                    
                    anime_id = None
                    while anime_id is None:
                        try:
                            anime_id = input_queue.get(timeout=5)
                        except queue.Empty:
                            safe_print("[INPUT] Timeout waiting for anime ID")
                            sys.stdout.flush()
                            break
                    
                    if anime_id:
                        search_episodes(updater, anime_id)
                    safe_print("\n[READY] Waiting for next command...")
                    sys.stdout.flush()
                    
                elif choice == 'exit' or choice == 'quit':
                    safe_print("\n[EXEC] Exiting...")
                    sys.stdout.flush()
                    break
                    
                else:
                    safe_print(f"\n[ERROR] Unknown command: {choice}")
                    safe_print("\n[READY] Waiting for next command...")
                    sys.stdout.flush()
                    
            except KeyboardInterrupt:
                safe_print("\n[EXEC] Interrupted")
                break
            except Exception as e:
                safe_print(f"\n[ERROR] {e}")
                import traceback
                traceback.print_exc()
                sys.stdout.flush()
                # Don't exit on error, keep waiting
                time.sleep(1)
    else:
        # ORIGINAL INTERACTIVE MODE (when run directly)
        safe_print("\n" + "="*80)
        safe_print("UPDATE MODES")
        safe_print("="*80)
        safe_print("1. [UPDATE] UPDATE ALL ANIME (full database update)")
        safe_print("2. [NEW] UPDATE RECENTLY UPDATED (smart - checks latest anime)")
        safe_print("3. [TARGET] UPDATE SPECIFIC ANIME BY ID")
        safe_print("4. [ADD] ADD NEW ANIME")
        safe_print("5. [STATS] CHECK STATS ONLY")
        safe_print("6. [SEARCH] SEARCH EPISODES BY ANIME")
        safe_print("="*80)
        
        choice = input("\nChoose (1-6): ").strip()
        
        if choice == "1":
            limit = input("Limit (press Enter for ALL): ").strip()
            limit = int(limit) if limit else None
            updater.update_all_anime(limit)
        
        elif choice == "2":
            pages = input("Pages to check (default 5): ").strip()
            pages = int(pages) if pages else 5
            updater.update_recently_updated(pages)
        
        elif choice == "3":
            anime_id = input("Enter anime ID: ").strip()
            if anime_id:
                title = input("Enter title (optional): ").strip()
                force = input("Force update all episodes? (y/n): ").strip().lower() == 'y'
                updater.update_anime(anime_id, title if title else None, force)
                updater.save_data()
        
        elif choice == "4":
            anime_id = input("Enter anime ID: ").strip()
            title = input("Enter anime title: ").strip()
            image_url = input("Enter image URL (optional): ").strip()
            if anime_id and title:
                updater.add_anime(anime_id, title, image_url if image_url else None)
                updater.save_data()
        
        elif choice == "5":
            show_stats(updater)
        
        elif choice == "6":
            anime_id = input("Enter anime ID to search: ").strip()
            if anime_id:
                search_episodes(updater, anime_id)
        
        else:
            safe_print("Invalid choice!")

def show_stats(updater):
    """Show database statistics"""
    safe_print(f"\n[DATABASE STATS]")
    safe_print("="*50)
    safe_print(f"   Total anime: {len(updater.anime_data.get('animes', {}))}")
    safe_print(f"   Total episodes: {len(updater.server_data.get('episodes', {}))}")
    
    # Count episodes by status
    success = sum(1 for e in updater.server_data.get('episodes', {}).values() if e.get('status') == 'success')
    failed = sum(1 for e in updater.server_data.get('episodes', {}).values() if e.get('status') == 'failed')
    safe_print(f"   Working episodes: {success}")
    safe_print(f"   Failed episodes: {failed}")
    
    # Count servers
    total_servers = 0
    sub_servers = 0
    dub_servers = 0
    raw_servers = 0
    
    for ep in updater.server_data.get('episodes', {}).values():
        servers = ep.get('servers', {})
        sub_count = len(servers.get('sub', []))
        dub_count = len(servers.get('dub', []))
        raw_count = len(servers.get('raw', []))
        
        sub_servers += sub_count
        dub_servers += dub_count
        raw_servers += raw_count
        total_servers += sub_count + dub_count + raw_count
    
    safe_print(f"   Total servers: {total_servers}")
    safe_print(f"     - SUB servers: {sub_servers}")
    safe_print(f"     - DUB servers: {dub_servers}")
    safe_print(f"     - RAW servers: {raw_servers}")
    safe_print("="*50)
    
    # Show last updated
    recent_anime = sorted(updater.anime_data.get('animes', {}).items(), 
                         key=lambda x: x[1].get('last_updated', ''), reverse=True)[:5]
    if recent_anime:
        safe_print("\n[RECENTLY UPDATED]")
        for anime_id, anime in recent_anime:
            safe_print(f"   * {anime['title']} - {anime.get('last_updated', 'Never')}")

def search_episodes(updater, anime_id):
    """Search episodes for an anime"""
    episodes = updater.get_all_episodes_for_anime(anime_id)
    anime_title = updater.anime_by_id.get(anime_id, {}).get('title', 'Unknown')
    safe_print(f"\n[EPISODES] {anime_title} ({anime_id}):")
    safe_print("="*60)
    
    if episodes:
        safe_print(f"   Total episodes: {len(episodes)}")
        safe_print("\n   Episode List:")
        for ep in episodes[:20]:
            ep_num = ep.get('episode_number')
            status = ep.get('status', 'unknown')
            servers = ep.get('servers', {})
            sub_count = len(servers.get('sub', []))
            dub_count = len(servers.get('dub', []))
            raw_count = len(servers.get('raw', []))
            
            status_icon = "[OK]" if status == 'success' else "[FAIL]"
            safe_print(f"   {status_icon} Episode {ep_num}: {sub_count} SUB, {dub_count} DUB, {raw_count} RAW")
        
        if len(episodes) > 20:
            safe_print(f"   ... and {len(episodes) - 20} more episodes")
    else:
        safe_print("   No episodes found for this anime")
    safe_print("="*60)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        safe_print("\n\n[STOPPED] Update interrupted by user")
    except Exception as e:
        safe_print(f"\n[ERROR] {e}")
        import traceback
        traceback.print_exc()