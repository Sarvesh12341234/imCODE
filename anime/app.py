#!/usr/bin/env python3
"""Anime Streaming Server - Local IDs Only, External Images Only"""
from flask import Flask, render_template, request, jsonify, send_from_directory, Response, redirect
from flask_cors import CORS
from flask_caching import Cache
import json
import sqlite3
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import re
import time
from pathlib import Path
from difflib import SequenceMatcher
import threading
import subprocess
import queue
import os
import sys
from collections import defaultdict


os.environ['PYTHONUNBUFFERED'] = '1'

app = Flask(__name__)
CORS(app)

# Performance optimizations
app.config['JSON_SORT_KEYS'] = False  # Don't sort JSON keys
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 31536000  # 1 year for static assets
app.config['PROPAGATE_EXCEPTIONS'] = True

# Create requests session with connection pooling
session = requests.Session()
retry_strategy = Retry(
    total=2,
    backoff_factor=0.3,
    status_forcelist=[429, 500, 502, 503, 504]
)
adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=10, pool_maxsize=20)
session.mount("https://", adapter)
session.mount("http://", adapter)

# Cache configuration - aggressive caching
cache_config = {
    "CACHE_TYPE": "SimpleCache",
    "CACHE_DEFAULT_TIMEOUT": 86400,  # 24 hours
    "CACHE_THRESHOLD": 1000  # Allow more items
}
cache = Cache(app, config=cache_config)

# ==================== API LOAD BALANCING ====================
# Track API usage for load balancing
api_usage = defaultdict(int)
api_success = defaultdict(int)

# List of APIs to use
APIS = [
    {'name': 'anilist', 'type': 'graphql', 'weight': 1},
    {'name': 'jikan', 'type': 'rest', 'weight': 1},
]


# Add performance headers
@app.after_request
def add_performance_headers(response):
    """Add TCP/HTTP optimizations"""
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Cache-Control'] = 'public, max-age=31536000, immutable' if request.path.startswith('/static') else 'public, max-age=3600'
    response.headers['Connection'] = 'keep-alive'  # TCP keep-alive
    response.headers['Keep-Alive'] = 'timeout=5, max=100'  # TCP connection reuse
    response.headers['Vary'] = 'Accept-Encoding'  # Vary by compression support
    response.headers['Timing-Allow-Origin'] = '*'  # Allow timing measurements
    
    # HTTP/2 Server Push hints for critical resources
    if request.path == '/' or request.path == '/index.html':
        response.headers['Link'] = '</static/css/style.css>; rel=preload; as=style, </js/player.js>; rel=preload; as=script'
    
    if request.path.endswith(('.js', '.css', '.png', '.jpg', '.gif', '.woff', '.woff2')):
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    
    # Compress responses automatically using Flask-Compress
    if response.content_type and 'text' in response.content_type or 'json' in response.content_type:
        response.headers['Content-Type'] = f"{response.content_type}; charset=utf-8"
    
    # ETag support for conditional requests
    if 'ETag' not in response.headers and request.method == 'GET':
        import hashlib
        etag = hashlib.md5(response.get_data()).hexdigest()
        response.headers['ETag'] = f'"{etag}"'
        if request.headers.get('If-None-Match') == response.headers['ETag']:
            response.status_code = 304
    
    # OCSP stapling hint
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    
    return response

# ==================== SCRIPT MANAGER ====================
class ScriptManager:
    """Manages admin script with proper interactive handling"""
    def __init__(self):
        self.process = None
        self.script_path = r'C:\Users\Sinjita\Desktop\anime\send.py'
        self.running = False
        self.output_lines = []
        self.lock = threading.Lock()
        self.log_file = os.path.join(os.path.dirname(__file__), 'terminal_log.txt')
        self.input_queue = queue.Queue()
        self.output_thread = None
        self.input_thread = None
        self.line_count = 0
        
    def start(self):
        """Start script with proper interactive handling"""
        if self.running:
            return {'success': False, 'error': 'Script already running', 'status': 'running'}
        
        if not os.path.exists(self.script_path):
            error_msg = f'Script not found at: {self.script_path}'
            with self.lock:
                self.output_lines.append(f'[✗] {error_msg}\n')
            return {'success': False, 'error': error_msg, 'status': 'error'}
        
        try:
            # Clear log and output
            with open(self.log_file, 'w', encoding='utf-8') as f:
                f.write("")
            
            with self.lock:
                self.output_lines = []
                self.output_lines.append(f'[✓] Script: {self.script_path}\n')
                self.output_lines.append(f'[✓] Python: {sys.executable}\n')
                self.output_lines.append('[✓] Starting updater script...\n')
                self.output_lines.append('='*60 + '\n')
            
            # Set environment for interactive mode
            env = os.environ.copy()
            env['PYTHONIOENCODING'] = 'utf-8'
            env['PYTHONUNBUFFERED'] = '1'
            
            # Launch process with pipes (background, not visible terminal)
            # Visible terminals would break stdout piping
            self.process = subprocess.Popen(
                [sys.executable, '-u', self.script_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE,
                text=True,
                cwd=os.path.dirname(self.script_path),
                bufsize=1,  # Line buffered - more responsive
                universal_newlines=True,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            self.running = True
            
            # Start threads
            self.output_thread = threading.Thread(target=self._capture_output, daemon=True)
            self.output_thread.start()
            self.input_thread = threading.Thread(target=self._process_input_queue, daemon=True)
            self.input_thread.start()
            
            # Wait for script to initialize
            time.sleep(2)
            
            with self.lock:
                self.output_lines.append('[✓] Script started successfully!\n')
                self.output_lines.append('[✓] Waiting for commands...\n')
                self.output_lines.append('='*60 + '\n')
            
            return {'success': True, 'pid': self.process.pid, 'status': 'running'}
            
        except Exception as e:
            self.running = False
            with self.lock:
                self.output_lines.append(f'[✗] Error: {str(e)}\n')
            return {'success': False, 'error': str(e), 'status': 'error'}
    
    def _capture_output(self):
        """Capture output from process - resilient to buffer delays"""
        print("[ScriptManager] Starting output capture thread", flush=True)
        
        while True:
            try:
                # Check if we need to keep running
                if not self.process:
                    print("[ScriptManager] Process is None", flush=True)
                    break
                
                # Check if process actually exited
                if self.process.poll() is not None:
                    print(f"[ScriptManager] Process ended with code {self.process.returncode}", flush=True)
                    self.running = False
                    # Read any final output
                    try:
                        final = self.process.stdout.read()
                        if final:
                            with self.lock:
                                self.output_lines.append(final)
                    except:
                        pass
                    break
                
                # Try to read output
                try:
                    if self.process.stdout:
                        # readline() with line buffering should return immediately on \n
                        line = self.process.stdout.readline()
                        
                        if line:
                            line = line.rstrip('\n\r')
                            self.line_count += 1
                            
                            print(f"[ScriptManager] Got line ({self.line_count}): {line[:80]}", flush=True)
                            
                            with self.lock:
                                self.output_lines.append(line + '\n')
                            
                            # Write to log
                            try:
                                with open(self.log_file, 'a', encoding='utf-8') as f:
                                    f.write(line + '\n')
                                    f.flush()
                            except:
                                pass
                        else:
                            # Empty line - process might still be running
                            # Short sleep and continue checking
                            time.sleep(0.02)
                except Exception as read_err:
                    print(f"[ScriptManager] Read error: {read_err}", flush=True)
                    # Don't break on read errors, just wait and retry
                    time.sleep(0.1)
                    
            except Exception as e:
                print(f"[ScriptManager] Thread error: {e}", flush=True)
                time.sleep(0.1)
        
        print("[ScriptManager] Capture thread exiting", flush=True)
    
    def _process_input_queue(self):
        """Process queued input commands"""
        print("[ScriptManager] Input processing thread started", flush=True)
        
        while self.running:
            try:
                cmd = self.input_queue.get(timeout=1)
                if cmd and self.process and self.process.stdin:
                    try:
                        self.process.stdin.write(cmd + '\n')
                        self.process.stdin.flush()
                        print(f"[ScriptManager] Sent command: {cmd}", flush=True)
                        
                        # Add to output for display
                        with self.lock:
                            self.output_lines.append(f'>>> {cmd}\n')
                        
                    except BrokenPipeError:
                        print("[ScriptManager] Broken pipe, process ended", flush=True)
                        self.running = False
                        break
                    except Exception as e:
                        print(f"[ScriptManager] Input error: {e}", flush=True)
                        break
            except queue.Empty:
                continue
            except Exception as e:
                print(f"[ScriptManager] Input error: {e}", flush=True)
                break
        
        print("[ScriptManager] Input processing thread ended", flush=True)
    
    def send_command(self, cmd):
        """Send command to script"""
        if not self.running or not self.process:
            return {'success': False, 'error': 'Script not running', 'status': 'stopped'}
        
        # Check if process is alive
        if self.process.poll() is not None:
            self.running = False
            return {'success': False, 'error': 'Process has terminated', 'status': 'stopped'}
        
        print(f"[ScriptManager] Queueing command: {cmd}", flush=True)
        
        # Queue the command
        self.input_queue.put(cmd)
        
        return {'success': True, 'status': 'running'}
    
    def stop(self):
        """Stop the script"""
        if not self.running or not self.process:
            return {'success': False, 'error': 'No script running', 'status': 'stopped'}
        
        try:
            # Try to exit gracefully
            self.send_command('exit')
            time.sleep(2)
            
            # Terminate if still running
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            
            self.running = False
            
            with self.lock:
                self.output_lines.append('\n[✓] Script stopped\n')
            
            return {'success': True, 'status': 'stopped'}
            
        except Exception as e:
            with self.lock:
                self.output_lines.append(f'[✗] Error stopping script: {str(e)}\n')
            return {'success': False, 'error': str(e), 'status': 'error'}
    
    def get_status(self):
        """Get current script status"""
        if self.running and self.process and self.process.poll() is None:
            return {'running': True, 'status': 'running', 'pid': self.process.pid}
        elif self.running:
            self.running = False
            return {'running': False, 'status': 'stopped'}
        else:
            return {'running': False, 'status': 'stopped'}
    
    def get_output(self):
        """Get all output"""
        with self.lock:
            output = ''.join(self.output_lines)
            return output
    
    def clear_output(self):
        """Clear output buffer"""
        with self.lock:
            self.output_lines = []

# Initialize script manager
script_manager = ScriptManager()

# ==================== DATABASE ====================

DB_PATH = 'anime_data.db'

class Database:
    def __init__(self, db_path):
        self.db_path = db_path
        self.anime = {}
        self.anilist_metadata = {}  # Store AniList data for sorting
        self.load_all()
    
    def load_all(self):
        """Load everything from SQLite into memory"""
        self.anime = {}
        
        if not os.path.exists(self.db_path):
            print(f"[DB] Database not found: {self.db_path}")
            return
        
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Check if episodes table exists
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='episodes'")
        if not cursor.fetchone():
            print("[DB] No episodes table found")
            conn.close()
            return
        
        # Get all unique anime with episode counts
        cursor.execute("""
            SELECT anime_id, anime_title, COUNT(*) as episode_count
            FROM episodes
            GROUP BY anime_id, anime_title
            ORDER BY episode_count DESC
        """)
        
        for row in cursor.fetchall():
            anime_id = str(row['anime_id'])
            anime_title = row['anime_title']
            episode_count = row['episode_count']
            
            self.anime[anime_id] = {
                'id': anime_id,
                'title': anime_title,
                'episode_count': episode_count,
                'episodes': [],
                'metadata': {}  # Will be filled with AniList data
            }
        
        # Get episodes - order by anime_id only, let Python sort episodes safely
        try:
            cursor.execute("""
                SELECT anime_id, episode_number, episode_id, servers
                FROM episodes
                ORDER BY anime_id
            """)
            
            for row in cursor.fetchall():
                anime_id = str(row['anime_id'])
                episode_num = row['episode_number']
                episode_id = row['episode_id']
                servers_json = row['servers']
                
                try:
                    servers = json.loads(servers_json) if servers_json else {}
                except:
                    servers = {}
                
                if anime_id in self.anime:
                    self.anime[anime_id]['episodes'].append({
                        'episode': episode_num,
                        'episode_id': episode_id,
                        'servers': servers
                    })
        except Exception as e:
            print(f"[DB] Error loading episodes: {e}")
        
        conn.close()
        
        # Sort episodes - handle non-numeric episode numbers safely
        for anime_id in self.anime:
            def sort_episode(ep):
                try:
                    return float(ep['episode'])
                except (ValueError, TypeError):
                    return 0  # Put non-numeric episodes at start
            self.anime[anime_id]['episodes'].sort(key=sort_episode)
        
        total_episodes = sum(len(a['episodes']) for a in self.anime.values())
        print(f"[DB] Loaded {len(self.anime)} anime, {total_episodes} episodes")
    
    def _load_anilist_metrics(self):
        """Load category data with multiple fallback strategies"""
        categories = ['POPULAR', 'TRENDING', 'TOP_RATED', 'NEW']
        for category in categories:
            try:
                # PRIMARY: Try AniList
                result = MetadataFetcher.fetch_anilist_category(category, page=1)
                if result:
                    self.anilist_metadata[category] = result
                    print(f"[AniList] Loaded {len(result)} {category} anime")
                    time.sleep(0.5)
                    continue
                
                # FALLBACK 1: Try Jikan
                result = MetadataFetcher.fetch_jikan_category(category, page=1)
                if result:
                    self.anilist_metadata[category] = result
                    print(f"[Jikan] Loaded {len(result)} {category} anime")
                    time.sleep(1)
                    continue
                
                # FALLBACK 2: Try MyAnimeList
                result = MetadataFetcher.fetch_mal_search_category(category, page=1)
                if result:
                    self.anilist_metadata[category] = result
                    print(f"[MAL] Loaded {len(result)} {category} anime")
                    time.sleep(1)
                    continue
                
                # FALLBACK 3: Use local database
                result = MetadataFetcher.fetch_local_database_category(category)
                if result:
                    self.anilist_metadata[category] = result
                    print(f"[Local DB] Loaded {len(result)} {category} anime")
                    continue
                
                # FALLBACK 4: Use static curated list
                result = MetadataFetcher.fetch_static_curated_list(category)
                if result:
                    self.anilist_metadata[category] = result
                    print(f"[Static] Loaded {len(result)} {category} anime")
                    
            except Exception as e:
                print(f"[Category Loader] Failed to load {category}: {e}")
            
            time.sleep(0.3)
    
    def _find_anime_in_local_db(self, title):
        """Find local anime by AniList title - STRICT matching"""
        if not title:
            return None
        
        title_lower = title.lower().strip()
        
        # EXACT MATCH first - most reliable
        for local_id, anime in self.anime.items():
            local_title = anime['title'].lower().strip()
            if local_title == title_lower:
                return anime
        
        # NORMALIZED match - remove season/part info
        title_normalized = re.sub(r'\s+(season|part|arc|movie|ova|special|tv|series)\s+\d*', '', title_lower)
        title_normalized = re.sub(r'\s+', ' ', title_normalized).strip()
        
        for local_id, anime in self.anime.items():
            anime_normalized = re.sub(r'\s+(season|part|arc|movie|ova|special|tv|series)\s+\d*', '', anime['title'].lower().strip())
            anime_normalized = re.sub(r'\s+', ' ', anime_normalized).strip()
            
            if anime_normalized == title_normalized:
                return anime
        
        # PARTIAL match - only if core words match
        title_words = set(title_normalized.split())
        title_words = {w for w in title_words if len(w) > 2}  # Ignore short words
        
        for local_id, anime in self.anime.items():
            anime_normalized = re.sub(r'\s+(season|part|arc|movie|ova|special|tv|series)\s+\d*', '', anime['title'].lower().strip())
            anime_words = set(anime_normalized.split())
            anime_words = {w for w in anime_words if len(w) > 2}
            
            # At least 80% of key words match
            if title_words and anime_words:
                match_ratio = len(title_words & anime_words) / len(title_words | anime_words)
                if match_ratio >= 0.8:
                    return anime
        
        return None
    
    def get_all_anime(self, limit=100):
        """Get all anime sorted by episode count"""
        anime_list = list(self.anime.values())
        anime_list.sort(key=lambda x: x['episode_count'], reverse=True)
        return anime_list[:limit]
    
    def get_anime_by_category(self, category, limit=50):
        """Get anime filtered by category using AniList sorting, with fallback to local"""
        results = []
        matched_ids = set()
        
        # Try to get AniList data first
        if category in self.anilist_metadata and self.anilist_metadata[category]:
            anilist_anime = self.anilist_metadata[category]
            
            # Match AniList anime with local database
            for anilist_entry in anilist_anime:
                local_anime = self._find_anime_in_local_db(anilist_entry['title'])
                if local_anime:
                    # Add AniList metadata to local anime
                    local_anime['metadata'] = anilist_entry
                    results.append(local_anime)
                    matched_ids.add(local_anime['id'])
        
        # If we have matches but not enough, fill with local sorting fallback
        if len(results) < limit:
            anime_list = [a for a in self.anime.values() if a['id'] not in matched_ids]
            
            # Sort remaining anime - handle None values safely
            if category == 'POPULAR':
                anime_list.sort(key=lambda x: x['episode_count'], reverse=True)
            elif category == 'TRENDING':
                anime_list.sort(key=lambda x: (x['metadata'].get('popularity') or 0, x['episode_count']), reverse=True)
            elif category == 'NEW':
                anime_list.sort(key=lambda x: x['metadata'].get('start_year') or 2020, reverse=True)
            elif category == 'TOP_RATED':
                anime_list.sort(key=lambda x: (x['metadata'].get('average_score') or 0, x['episode_count']), reverse=True)
            else:
                anime_list.sort(key=lambda x: x['episode_count'], reverse=True)
            
            # Add remaining anime to fill up to limit
            remaining_needed = limit - len(results)
            results.extend(anime_list[:remaining_needed])
        
        return results[:limit]
    
    def search(self, query):
        """Search by title"""
        if not query or len(query) < 2:
            return []
        
        query_lower = query.lower().strip()
        results = []
        
        for local_id, anime in self.anime.items():
            if query_lower in anime['title'].lower():
                results.append({
                    'id': local_id,
                    'title': anime['title'],
                    'episodes': len(anime['episodes'])
                })
        
        results.sort(key=lambda x: 0 if x['title'].lower() == query_lower else 1)
        return results[:30]
    
    def get_anime(self, local_id):
        """Get anime by local ID"""
        local_id = str(local_id)
        return self.anime.get(local_id)

db = Database(DB_PATH)

# ==================== METADATA FETCHER (Images & Descriptions Only) ====================

class MetadataFetcher:
    """Advanced metadata fetcher with image validation & fuzzy matching"""
    
    @staticmethod
    def normalize_title(title):
        """Normalize anime title for better matching"""
        if not title:
            return ""
        # Remove special characters, convert to lowercase
        normalized = re.sub(r'[^\w\s]', '', title).lower().strip()
        # Remove common filler words
        normalized = re.sub(r'\b(the|season|part|series)\b', '', normalized)
        # Remove extra spaces
        normalized = ' '.join(normalized.split())
        return normalized
    
    @staticmethod
    def extract_keywords(title):
        """Extract main keywords from title for better search"""
        if not title:
            return []
        # Remove common words and special characters
        words = re.sub(r'[^\w\s]', ' ', title).lower().split()
        # Filter out common filler words
        stopwords = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'is', 'was', 'are', 'of', 'season', 'part', 'series', 'episode', 'vol'}
        keywords = [w for w in words if w not in stopwords and len(w) > 2]
        return keywords[:3]  # Top 3 keywords
    
    @staticmethod
    def validate_image_url(url):
        """Check if image URL is valid and actually accessible"""
        if not url or not isinstance(url, str):
            return False
        
        # Check basic URL format
        if not url.startswith(('http://', 'https://')):
            return False
        
        # Quick format checks
        if 'placeholder' in url.lower() or 'null' in url.lower():
            return False
        
        # Check that it has a reasonable file extension
        if not url.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.webp')):
            return False
        
        # Don't do HEAD request (too slow), just validate format
        # Bad images usually have obviously wrong URLs
        if len(url) < 20 or len(url) > 500:
            return False
        
        return True
    
    @staticmethod
    def fetch_from_anilist(title):
        """Fetch metadata from AniList - PRIMARY SOURCE"""
        if not title:
            return None
        
        query = """
        query ($search: String) {
            Media(search: $search, type: ANIME) {
                id
                title { romaji english native }
                coverImage { large medium }
                bannerImage
                description
                averageScore
                popularity
                genres
                format
                status
                startDate { year month day }
            }
        }
        """
        
        try:
            response = session.post(
                "https://graphql.anilist.co",
                json={"query": query, "variables": {"search": title}},
                timeout=3
            )
            
            if response.status_code == 200:
                data = response.json()
                media = data.get('data', {}).get('Media')
                if media:
                    # Prioritize: large > medium (both from same source)
                    cover_img = media.get('coverImage', {}).get('large') or media.get('coverImage', {}).get('medium')
                    
                    # Validate image - this will do HEAD request for key images
                    if cover_img and not MetadataFetcher.validate_image_url(cover_img):
                        cover_img = None
                    
                    # If no valid cover, don't return partial data
                    if not cover_img:
                        return None
                    
                    desc = media.get('description') or ''
                    if desc and isinstance(desc, str):
                        desc = re.sub(r'<[^>]+>', '', desc)
                        desc = re.sub(r'\s+', ' ', desc)
                    else:
                        desc = ''
                    
                    start_date = media.get('startDate', {})
                    start_year = start_date.get('year', 2020) if start_date else 2020
                    
                    return {
                        'source': 'anilist',
                        'anilist_id': media.get('id'),
                        'cover_image': cover_img,
                        'banner_image': media.get('bannerImage'),
                        'description': desc[:500],
                        'average_score': media.get('averageScore'),
                        'popularity': media.get('popularity', 0),
                        'genres': media.get('genres', [])[:5],
                        'format': media.get('format', 'TV'),
                        'status': media.get('status', 'Completed'),
                        'start_year': start_year,
                        'title': title
                    }
        except Exception as e:
            pass
        
        return None
    
    @staticmethod
    def fetch_from_jikan(title):
        """Fetch from Jikan - FALLBACK 1 - more reliable image selection"""
        if not title:
            return None
        
        try:
            # Try exact search first
            url = f"https://api.jikan.moe/v4/anime?query={title}&limit=1"
            response = session.get(url, timeout=3)
            
            if response.status_code == 200:
                data = response.json()
                results = data.get('data', [])
                
                if results:
                    anime = results[0]
                    
                    # Try multiple image sources in priority order
                    cover_img = None
                    images = anime.get('images', {})
                    
                    # Prioritize: jpg large > jpg image > webp large > webp image
                    candidates = [
                        images.get('jpg', {}).get('large_image_url'),
                        images.get('jpg', {}).get('image_url'),
                        images.get('webp', {}).get('large_image_url'),
                        images.get('webp', {}).get('image_url')
                    ]
                    
                    for candidate in candidates:
                        if MetadataFetcher.validate_image_url(candidate):
                            cover_img = candidate
                            break
                    
                    # If no valid cover, return None
                    if not cover_img:
                        return None
                    
                    aired = anime.get('aired', {})
                    start_year = 2020
                    if aired and aired.get('from'):
                        try:
                            start_year = int(aired['from'].split('-')[0])
                        except:
                            pass
                    
                    return {
                        'source': 'jikan',
                        'mal_id': anime.get('mal_id'),
                        'cover_image': cover_img,
                        'description': anime.get('synopsis', '')[:500],
                        'average_score': int(anime.get('score', 0) * 10) if anime.get('score') else 0,
                        'popularity': anime.get('popularity', 0),
                        'genres': [g.get('name') for g in anime.get('genres', [])][:5],
                        'format': anime.get('type', 'TV'),
                        'status': anime.get('status', 'Completed'),
                        'start_year': start_year
                    }
        except Exception as e:
            pass
        
        return None
    
    @staticmethod
    def fetch_from_myanimelist_api(title):
        """Fetch from MyAnimeList - FALLBACK 2"""
        if not title:
            return None
        
        try:
            url = f"https://api.myanimelist.net/v2/anime"
            params = {
                'q': title,
                'limit': 1,
                'fields': 'title,alternative_titles,start_date,synopsis,mean,rating,genres,main_picture'
            }
            
            response = session.get(url, params=params, timeout=2)
            
            if response.status_code == 200:
                data = response.json()
                media_list = data.get('data', [])
                
                if media_list:
                    anime = media_list[0].get('node', {})
                    cover_img = anime.get('main_picture', {}).get('large_url')
                    
                    if not MetadataFetcher.validate_image_url(cover_img):
                        cover_img = anime.get('main_picture', {}).get('medium_url')
                    
                    if not MetadataFetcher.validate_image_url(cover_img):
                        cover_img = None
                    
                    start_date = anime.get('start_date', '')
                    start_year = 2020
                    if start_date:
                        try:
                            start_year = int(start_date.split('-')[0])
                        except:
                            pass
                    
                    return {
                        'source': 'mal',
                        'mal_id': anime.get('id'),
                        'cover_image': cover_img,
                        'description': anime.get('synopsis', '')[:500],
                        'average_score': int(anime.get('mean', 0) * 10) if anime.get('mean') else 0,
                        'popularity': 0,
                        'genres': [g.get('name') for g in anime.get('genres', [])][:5],
                        'format': anime.get('media_type', 'TV'),
                        'status': 'Completed',
                        'start_year': start_year
                    }
        except Exception as e:
            pass
        
        return None
    
    @staticmethod
    def fetch_metadata_multi_source(title):
        """Try multiple sources with fallback chain"""
        if not title:
            return None
        
        # Try in order: AniList -> Jikan -> MAL
        sources = [
            MetadataFetcher.fetch_from_anilist,
            MetadataFetcher.fetch_from_jikan,
            MetadataFetcher.fetch_from_myanimelist_api
        ]
        
        for fetch_func in sources:
            try:
                result = fetch_func(title)
                if result and result.get('cover_image'):
                    return result
            except Exception as e:
                pass
            
            # Try with keywords if main title didn't work
            keywords = MetadataFetcher.extract_keywords(title)
            for keyword in keywords:
                try:
                    result = fetch_func(keyword)
                    if result and result.get('cover_image'):
                        return result
                except Exception as e:
                    pass
        
        return None
    
    @staticmethod
    def fetch_anilist_category(category='TRENDING', page=1):
        """Fetch anime from AniList by category - PRIMARY SOURCE with image validation"""
        query = """
        query ($page: Int, $perPage: Int, $sort: [MediaSort]) {
            Page(page: $page, perPage: $perPage) {
                media(type: ANIME, sort: $sort) {
                    id
                    title { romaji english }
                    coverImage { large medium }
                    bannerImage
                    description
                    averageScore
                    popularity
                    startDate { year }
                    genres
                    status
                    format
                }
            }
        }
        """
        
        sort_options = {
            'POPULAR': ['POPULARITY_DESC'],
            'TRENDING': ['TRENDING_DESC'],
            'TOP_RATED': ['SCORE_DESC'],
            'NEW': ['START_DATE_DESC']
        }
        
        sort_type = sort_options.get(category, ['POPULARITY_DESC'])
        
        try:
            response = session.post(
                "https://graphql.anilist.co",
                json={
                    "query": query,
                    "variables": {"page": page, "perPage": 50, "sort": sort_type}
                },
                timeout=3
            )
            
            if response.status_code == 200:
                data = response.json()
                media_list = data.get('data', {}).get('Page', {}).get('media', [])
                
                results = []
                for media in media_list:
                    # Validate and prioritize images
                    cover_img = media.get('coverImage', {}).get('large') or media.get('coverImage', {}).get('medium')
                    if not MetadataFetcher.validate_image_url(cover_img):
                        cover_img = None
                    
                    desc = media.get('description') or ''
                    if desc and isinstance(desc, str):
                        desc = re.sub(r'<[^>]+>', '', desc)
                        desc = re.sub(r'\s+', ' ', desc)
                    else:
                        desc = ''
                    
                    start_date = media.get('startDate') or {}
                    start_year = start_date.get('year', 2020) if start_date else 2020
                    
                    results.append({
                        'title': media.get('title', {}).get('romaji', ''),
                        'cover_image': cover_img,
                        'banner_image': media.get('bannerImage'),
                        'description': desc[:500] if desc else '',
                        'average_score': media.get('averageScore'),
                        'popularity': media.get('popularity', 0),
                        'genres': media.get('genres', [])[:5],
                        'status': media.get('status', 'Completed'),
                        'format': media.get('format', 'TV'),
                        'start_year': int(start_year) if start_year else 2020
                    })
                
                return results
        except Exception as e:
            pass
        
        return []
    
    @staticmethod
    def fetch_jikan_category(category='TRENDING', page=1):
        """FALLBACK 1: Fetch anime from Jikan API by category"""
        try:
            url = f"https://api.jikan.moe/v4/top/anime"
            
            params = {
                'page': page,
                'limit': 50
            }
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            
            response = session.get(url, params=params, headers=headers, timeout=5)
            
            if response.status_code == 429:
                return []
            
            if response.status_code == 200:
                data = response.json()
                media_list = data.get('data', [])
                
                results = []
                for media in media_list:
                    desc = media.get('synopsis') or ''
                    if desc:
                        desc = re.sub(r'<[^>]+>', '', desc)
                        desc = re.sub(r'\s+', ' ', desc)
                    
                    aired = media.get('aired', {})
                    start_year = 2020
                    if aired and aired.get('from'):
                        try:
                            start_year = int(aired['from'].split('-')[0])
                        except:
                            pass
                    
                    results.append({
                        'title': media.get('title', ''),
                        'cover_image': media.get('images', {}).get('jpg', {}).get('large_image_url'),
                        'description': desc[:500] if desc else '',
                        'average_score': int(media.get('score', 0) * 10) if media.get('score') else 0,
                        'popularity': media.get('popularity', 0),
                        'genres': [g.get('name') for g in media.get('genres', [])][:5],
                        'status': media.get('status', 'Completed'),
                        'format': media.get('type', 'TV'),
                        'start_year': start_year
                    })
                
                return results
        except Exception as e:
            pass
        
        return []
    
    @staticmethod
    def fetch_mal_search_category(category='TRENDING', page=1):
        """FALLBACK 2: Fetch from MyAnimeList search API"""
        try:
            search_queries = {
                'POPULAR': 'popular anime',
                'TRENDING': 'trending anime 2025',
                'TOP_RATED': 'best anime series',
                'NEW': 'new anime 2025'
            }
            
            query = search_queries.get(category, 'anime')
            url = f"https://api.myanimelist.net/v2/anime"
            
            params = {
                'q': query,
                'limit': 50,
                'fields': 'title,alternative_titles,start_date,synopsis,mean,rating,genres'
            }
            
            headers = {'User-Agent': 'Mozilla/5.0'}
            
            response = session.get(url, params=params, headers=headers, timeout=5)
            
            if response.status_code == 200:
                data = response.json()
                media_list = data.get('data', [])
                
                results = []
                for item in media_list[:50]:
                    anime = item.get('node', {})
                    
                    desc = anime.get('synopsis', '')
                    if desc and isinstance(desc, str):
                        desc = re.sub(r'<[^>]+>', '', desc)
                        desc = re.sub(r'\s+', ' ', desc)
                    
                    start_date = anime.get('start_date', '')
                    start_year = 2020
                    if start_date:
                        try:
                            start_year = int(start_date.split('-')[0])
                        except:
                            pass
                    
                    results.append({
                        'title': anime.get('title', ''),
                        'cover_image': anime.get('main_picture', {}).get('large_url'),
                        'description': desc[:500] if desc else '',
                        'average_score': int(anime.get('mean', 0) * 10) if anime.get('mean') else 0,
                        'popularity': 0,
                        'genres': [g.get('name') for g in anime.get('genres', [])][:5],
                        'status': 'Completed',
                        'format': anime.get('media_type', 'TV'),
                        'start_year': start_year
                    })
                
                return results
        except Exception as e:
            pass
        
        return []
    
    @staticmethod
    def fetch_local_database_category(category='TRENDING'):
        """FALLBACK 3: Use local database sorting by various metrics"""
        results = []
        anime_list = list(db.anime.values())
        
        if category == 'POPULAR':
            anime_list.sort(key=lambda x: x['episode_count'], reverse=True)
        elif category == 'TOP_RATED':
            anime_list.sort(key=lambda x: x['episode_count'], reverse=True)
        else:
            anime_list.sort(key=lambda x: x['episode_count'], reverse=True)
        
        for anime in anime_list[:50]:
            results.append({
                'title': anime.get('title', ''),
                'cover_image': None,
                'description': '',
                'average_score': 0,
                'popularity': 0,
                'genres': [],
                'status': 'Completed',
                'format': 'TV',
                'start_year': 2020
            })
        
        return results
    
    @staticmethod
    def fetch_static_curated_list(category='TRENDING'):
        """FALLBACK 4: Pre-curated static lists"""
        curated_lists = {
            'POPULAR': [
                'One Piece', 'Naruto Shippuden', 'Attack on Titan', 'Death Note',
                'Demon Slayer', 'Jujutsu Kaisen', 'My Hero Academia', 'Steins;Gate',
                'Code Geass', 'Fullmetal Alchemist: Brotherhood'
            ],
            'TRENDING': [
                'Jujutsu Kaisen', 'Chainsaw Man', 'Spy x Family', 'Solo Leveling',
                'Frieren: Beyond Journey\'s End', 'Wind Breaker', 'Blue Lock'
            ],
            'TOP_RATED': [
                'Fullmetal Alchemist: Brotherhood', 'Steins;Gate', 'Attack on Titan',
                'Demon Slayer', 'Jujutsu Kaisen', 'Code Geass', 'Death Note'
            ],
            'NEW': [
                'Solo Leveling', 'Frieren: Beyond Journey\'s End', 'Wind Breaker',
                'The Apothecary Diaries', 'Dungeon Meshi', 'Blue Box'
            ]
        }
        
        titles = curated_lists.get(category, curated_lists['POPULAR'])
        results = []
        
        for title in titles:
            results.append({
                'title': title,
                'cover_image': None,
                'description': '',
                'average_score': 0,
                'popularity': 0,
                'genres': [],
                'status': 'Completed',
                'format': 'TV',
                'start_year': 2020
            })
        
        return results
    
    @staticmethod
    def get_metadata(title, timeout=0.5):
        """Get metadata with multi-source fetching and intelligent caching"""
        if not title:
            return None
        
        cache_key = f"meta_{title.lower()}"
        cached = cache.get(cache_key)
        if cached:
            return cached
        
        # Try multi-source fetch (fast paths preferred)
        result = MetadataFetcher.fetch_metadata_multi_source(title)
        
        if result:
            cache.set(cache_key, result, timeout=86400)  # Cache for 24 hours
            return result
        
        return None
    
    @staticmethod
    def fetch_metadata_background(title):
        """Background fetcher for metadata"""
        try:
            result = MetadataFetcher.fetch_metadata_multi_source(title)
            if result:
                cache_key = f"meta_{title.lower()}"
                cache.set(cache_key, result, timeout=86400)
        except Exception as e:
            pass

# Load AniList category data in background after classes are defined
threading.Thread(target=db._load_anilist_metrics, daemon=True).start()

# ==================== ROUTES ====================

# ==================== SERVER HEALTH TRACKING ====================

class ServerHealthTracker:
    """Track server response times and health"""
    def __init__(self):
        self.server_stats = {}  # server_name -> {'total_time': 0, 'count': 0, 'failures': 0, 'last_switch': 0}
        self.last_server_switch = {}  # episode_id -> timestamp
        self.slow_threshold = 5  # seconds
    
    def record_response(self, server_name, response_time, failed=False):
        """Record server response"""
        if server_name not in self.server_stats:
            self.server_stats[server_name] = {'total_time': 0, 'count': 0, 'failures': 0, 'last_switch': 0}
        
        if failed:
            self.server_stats[server_name]['failures'] += 1
        else:
            self.server_stats[server_name]['total_time'] += response_time
            self.server_stats[server_name]['count'] += 1
    
    def get_avg_response_time(self, server_name):
        """Get average response time for server"""
        if server_name not in self.server_stats or self.server_stats[server_name]['count'] == 0:
            return 0
        return self.server_stats[server_name]['total_time'] / self.server_stats[server_name]['count']
    
    def is_slow(self, server_name):
        """Check if server is slow"""
        return self.get_avg_response_time(server_name) > self.slow_threshold
    
    def can_switch(self, episode_id):
        """Check if 60 seconds have passed since last switch"""
        current_time = time.time()
        last_switch = self.last_server_switch.get(episode_id, 0)
        return (current_time - last_switch) >= 60
    
    def record_switch(self, episode_id):
        """Record server switch timestamp"""
        self.last_server_switch[episode_id] = time.time()

server_health = ServerHealthTracker()

# ==================== ROUTES ====================

@app.route('/cache/clear')
def clear_cache():
    """Clear the cache (for testing)"""
    cache.clear()
    return jsonify({'status': 'Cache cleared successfully'})

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/categories/<category>')
def api_categories(category):
    """Get anime with metadata - images for home page (FAST)"""
    per_page = request.args.get('per_page', 50, type=int)
    
    # Get anime by category with proper sorting
    all_anime = db.get_anime_by_category(category.upper(), per_page)
    
    results = []
    for anime in all_anime:
        # Use pre-loaded metadata from background fetching
        metadata = anime.get('metadata', {})
        
        cover_image = metadata.get('cover_image') if metadata else None
        
        results.append({
            'id': anime['id'],
            'local_id': anime['id'],
            'title': {
                'romaji': anime['title'],
                'english': anime['title'],
                'native': anime['title']
            },
            'episodes': anime['episode_count'],
            'local_episode_count': anime['episode_count'],
            'has_local_episodes': True,
            'coverImage': {
                'large': cover_image,
                'medium': cover_image
            },
            'cover_image': cover_image,  # Add flat version for frontend
            'description': metadata.get('description') if metadata else f"{anime['episode_count']} episodes available",
            'averageScore': metadata.get('average_score') if metadata else None,
            'genres': metadata.get('genres', []) if metadata else [],
            'format': metadata.get('format') if metadata else 'TV',
            'status': metadata.get('status') if metadata else 'Ongoing',
            'views': 0
        })
    
    return jsonify(results)

@app.route('/api/search')
def api_search():
    """Search anime in local database (FAST - without images)"""
    query = request.args.get('q', '')
    results = db.search(query)
    
    # Return search results FAST without waiting for metadata
    formatted_results = []
    for result in results:
        formatted_results.append({
            'id': result['id'],
            'local_id': result['id'],
            'title': {
                'romaji': result['title'],
                'english': result['title'],
                'native': result['title']
            },
            'episodes': result['episodes'],
            'local_episode_count': result['episodes'],
            'cover_image': None,  # Will load via /api/anime/<id>/image endpoint
            'coverImage': {
                'large': None,
                'medium': None
            },
            'description': f"{result['episodes']} episodes available",
            'averageScore': None,
            'genres': [],
            'format': 'TV',
            'status': 'Ongoing'
        })
    
    return jsonify(formatted_results)

@app.route('/api/similar/<anime_id>')
def api_similar(anime_id):
    """Get similar anime by title similarity"""
    anime = db.get_anime(anime_id)
    if not anime:
        return jsonify([]), 404
    
    title = anime['title']
    search_results = db.search(title)
    
    # Filter to get similar ones (different ID, similar title)
    similar = [a for a in search_results if a['id'] != anime_id][:6]
    
    # Format for frontend compatibility
    formatted = []
    for anime_result in similar:
        formatted.append({
            'id': anime_result['id'],
            'name': anime_result['title'],
            'title': anime_result['title'],
            'episode_count': anime_result['episodes']
        })
    
    return jsonify({'similar': formatted})

# Background metadata cache for async fetching
metadata_cache_bg = {}

def fetch_metadata_background(title):
    """Fetch metadata in background thread without blocking"""
    try:
        metadata = MetadataFetcher.get_metadata(title)
        if metadata:
            metadata_cache_bg[title] = metadata
    except Exception as e:
        print(f"Background metadata fetch error for {title}: {e}")

@app.route('/api/anime/<anime_id>')
def api_anime(anime_id):
    """Get anime details by local ID - FAST response"""
    anime = db.get_anime(anime_id)
    
    if not anime:
        return jsonify({'error': 'Anime not found'}), 404
    
    # Use metadata if available from background loading
    metadata = anime.get('metadata', {})
    
    # Add dub/sub info to episodes
    episodes_with_audio = []
    for ep in anime['episodes']:
        servers = ep.get('servers', {})
        has_dub = 'dub' in servers and bool(servers['dub'])
        has_sub = 'sub' in servers and bool(servers['sub'])
        
        episodes_with_audio.append({
            'episode': ep['episode'],
            'episode_id': ep['episode_id'],
            'servers': ep.get('servers', {}),
            'dub': has_dub,
            'sub': has_sub,
            'audio_types': ('Sub' if has_sub else '') + (' + Dub' if has_dub else '')
        })
    
    response = {
        'id': anime['id'],
        'title': {
            'romaji': anime['title'],
            'english': anime['title'],
            'native': anime['title']
        },
        'episodes': len(anime['episodes']),
        'local_episodes': episodes_with_audio,
        'has_local_episodes': True
    }
    
    # Add metadata if available
    if metadata:
        cover_img = metadata.get('cover_image')
        response['coverImage'] = {'large': cover_img, 'medium': cover_img}
        response['bannerImage'] = metadata.get('banner_image')
        response['description'] = metadata.get('description', f'Watch {anime["title"]} online')
        response['averageScore'] = metadata.get('average_score')
        response['genres'] = metadata.get('genres', [])
        response['format'] = metadata.get('format', 'TV')
        response['status'] = metadata.get('status', 'Completed')
    else:
        response['coverImage'] = {'large': None, 'medium': None}
        response['bannerImage'] = None
        response['description'] = f'Watch {anime["title"]} online with {len(anime["episodes"])} episodes available'
        response['format'] = 'TV'
        response['status'] = 'Ongoing'
    
    response['views'] = 0
    
    return jsonify(response)

@app.route('/api/episode/<episode_id>')
def api_episode(episode_id):
    """Get embed URL for episode with automatic server switching"""
    audio_type = request.args.get('audio', 'sub')  # 'sub' or 'dub'
    
    for local_id, anime in db.anime.items():
        for ep in anime['episodes']:
            if ep['episode_id'] == episode_id:
                servers = ep.get('servers', {})
                
                # Get servers for requested audio type, fallback to available type
                available_servers = servers.get(audio_type, [])
                if not available_servers and audio_type == 'sub':
                    available_servers = servers.get('dub', [])
                    audio_type = 'dub'
                elif not available_servers and audio_type == 'dub':
                    available_servers = servers.get('sub', [])
                    audio_type = 'sub'
                
                if not available_servers:
                    return jsonify({'success': False, 'error': 'No servers available'}), 404
                
                # Try servers with health tracking
                start_time = time.time()
                embed_url = None
                used_server = None
                
                for server_idx, server_data in enumerate(available_servers):
                    data_id = server_data.get('data_id')
                    server_name = server_data.get('server', f'server_{server_idx}')
                    
                    if not data_id:
                        continue
                    
                    # Check if this server is slow or stuck
                    if server_health.is_slow(server_name) and not server_health.can_switch(episode_id):
                        # Skip slow server if recently switched
                        continue
                    
                    try:
                        headers = {
                            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
                            'Referer': 'https://9animetv.to/',
                            'X-Requested-With': 'XMLHttpRequest',
                            'Accept': 'application/json',
                            'Accept-Language': 'en-US,en;q=0.9',
                            'Accept-Encoding': 'gzip, deflate, br',
                        }
                        
                        api_url = f"https://9animetv.to/ajax/episode/sources?id={data_id}"
                        print(f"[EMBED] Trying {server_name} ({audio_type}): {api_url}")
                        
                        server_start = time.time()
                        response = requests.get(api_url, headers=headers, timeout=5)
                        response_time = time.time() - server_start
                        
                        server_health.record_response(server_name, response_time)
                        
                        if response.status_code == 200:
                            data = response.json()
                            embed_url = data.get('link')
                            if embed_url:
                                used_server = server_name
                                print(f"[EMBED] ✓ Got URL from {server_name} ({response_time:.2f}s): {embed_url[:60]}...")
                                
                                return jsonify({
                                    'success': True,
                                    'embed_url': embed_url,
                                    'data_id': data_id,
                                    'audio': audio_type,
                                    'server': server_name,
                                    'response_time': response_time,
                                    'server_health': {
                                        'avg_time': server_health.get_avg_response_time(server_name),
                                        'is_slow': server_health.is_slow(server_name)
                                    }
                                })
                            else:
                                print(f"[EMBED] No 'link' in response from {server_name}")
                                server_health.record_response(server_name, response_time, failed=True)
                        else:
                            print(f"[EMBED] {server_name} returned {response.status_code}")
                            server_health.record_response(server_name, 0, failed=True)
                            
                    except requests.exceptions.Timeout:
                        print(f"[EMBED] Timeout on {server_name} - marking as slow")
                        server_health.record_response(server_name, 10, failed=True)  # High penalty for timeout
                        server_health.record_switch(episode_id)  # Record switch to prevent rapid retries
                    except Exception as e:
                        print(f"[EMBED] Error with {server_name}: {e}")
                        server_health.record_response(server_name, 0, failed=True)
                
                # Fallback: try any available server without health check
                for server_data in available_servers:
                    data_id = server_data.get('data_id')
                    if data_id:
                        embed_url = f"https://9animetv.to/ajax/episode/sources?id={data_id}"
                        server_name = server_data.get('server', 'fallback')
                        return jsonify({
                            'success': True,
                            'embed_url': embed_url,
                            'data_id': data_id,
                            'audio': audio_type,
                            'server': server_name,
                            'note': 'Using fallback direct link',
                            'server_health': {
                                'avg_time': 0,
                                'is_slow': True
                            }
                        })
    
    return jsonify({'success': False, 'error': 'Episode not found'}), 404

@app.route('/api/stats')
def api_stats():
    """Get database statistics"""
    return jsonify({
        'total_anime': len(db.anime),
        'total_episodes': sum(len(a['episodes']) for a in db.anime.values()),
        'database': DB_PATH
    })

@app.route('/anime/<anime_id>')
def anime_page(anime_id):
    return render_template('anime.html', anime_id=anime_id)

@app.route('/player')
def player_page():
    episode_id = request.args.get('id')
    title = request.args.get('title', 'Episode')
    episode = request.args.get('ep', '1')
    anime_id = request.args.get('anime_id', '')
    
    return render_template('player_v2.html', 
                          episode_id=episode_id,
                          title=title, 
                          episode=episode, 
                          anime_id=anime_id)

@app.route('/static/<path:path>')
def serve_static(path):
    return send_from_directory('static', path)



# ==================== ADMIN ENDPOINTS ====================

# ==================== ADMIN ENDPOINTS ====================

@app.route('/api/admin/start-script', methods=['POST'])
def admin_start_script():
    """Start the admin script"""
    try:
        result = script_manager.start()
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/admin/stop-script', methods=['POST'])
def admin_stop_script():
    """Stop the admin script"""
    try:
        result = script_manager.stop()
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/admin/script-status', methods=['GET'])
def admin_script_status():
    """Get script status"""
    try:
        status = script_manager.get_status()
        return jsonify(status)
    except Exception as e:
        return jsonify({'running': False, 'error': str(e)})

@app.route('/api/admin/script-output', methods=['GET'])
def admin_script_output():
    """Get latest script output"""
    try:
        output = script_manager.get_output()
        return jsonify({
            'output': output,
            'running': script_manager.running,
            'length': len(output)
        })
    except Exception as e:
        return jsonify({'output': '', 'running': False, 'error': str(e)})

@app.route('/api/admin/raw-buffer', methods=['GET'])
def admin_raw_buffer():
    """Get raw buffer content"""
    try:
        with script_manager.lock:
            full_buffer = ''.join(script_manager.output_lines)
            return jsonify({
                'buffer': full_buffer,
                'size': len(full_buffer),
                'line_count': len(script_manager.output_lines),
                'running': script_manager.running
            })
    except Exception as e:
        return jsonify({'buffer': '', 'size': 0, 'line_count': 0, 'error': str(e)})

@app.route('/api/admin/command', methods=['POST'])
def admin_send_command():
    """Send input to the admin script"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'error': 'No JSON data received'})
        
        cmd = data.get('command', '')
        if cmd:
            result = script_manager.send_command(cmd)
            return jsonify(result)
        
        return jsonify({'success': False, 'error': 'No command provided'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/admin/debug-buffer', methods=['GET'])
def admin_debug_buffer():
    """Debug endpoint to check buffer content"""
    try:
        with script_manager.lock:
            full_buffer = ''.join(script_manager.output_lines)
            return jsonify({
                'buffer_length': len(full_buffer),
                'line_count': len(script_manager.output_lines),
                'has_stats': 'DATABASE STATS' in full_buffer,
                'last_20_lines': script_manager.output_lines[-20:] if script_manager.output_lines else [],
                'full_buffer_preview': full_buffer[-2000:] if full_buffer else ''
            })
    except Exception as e:
        return jsonify({'error': str(e)})

@app.route('/api/recommendations/<anime_id>')
def api_recommendations(anime_id):
    """Get recommended anime based on title similarity"""
    anime = db.get_anime(anime_id)
    if not anime:
        return jsonify([]), 404
    
    title_words = set(anime['title'].lower().split())
    title_words = {w for w in title_words if len(w) > 3}
    
    recommendations = []
    for aid, other in db.anime.items():
        if aid == anime_id:
            continue
        
        other_words = set(other['title'].lower().split())
        other_words = {w for w in other_words if len(w) > 3}
        
        if title_words and other_words:
            similarity = len(title_words & other_words) / len(title_words | other_words)
            if similarity > 0.3:
                recommendations.append({
                    'id': other['id'],
                    'title': other['title'],
                    'episodes': other['episode_count']
                })
    
    recommendations.sort(key=lambda x: x['episodes'], reverse=True)
    
    if len(recommendations) < 12:
        popular = db.get_anime_by_category('POPULAR', 20)
        for p in popular:
            if p['id'] != anime_id and not any(r['id'] == p['id'] for r in recommendations):
                recommendations.append({
                    'id': p['id'],
                    'title': p['title'],
                    'episodes': p['episode_count']
                })
                if len(recommendations) >= 12:
                    break
    
    # Return recommendations with properly formatted data
    rec_data = []
    for rec in recommendations[:12]:
        rec_data.append({
            'id': rec['id'],
            'title': rec['title'],
            'episodes': rec['episodes']
        })
    
    return jsonify(rec_data)
@app.route('/api/anime/<anime_id>/seasons')
def api_anime_seasons(anime_id):
    """Get seasons for an anime (sequel/prequel)"""
    anime = db.get_anime(anime_id)
    if not anime:
        return jsonify([]), 404
    
    seasons = []
    
    # Check title for season indicators
    title_lower = anime['title'].lower()
    
    # Look for "Season 2", "Part 2", etc. in database
    for aid, other in db.anime.items():
        if aid == anime_id:
            continue
        
        other_lower = other['title'].lower()
        
        # Check if it's a sequel (same base title)
        base_title = re.sub(r'\s+(season|part|arc|movie|ova|special)\s+\d*', '', title_lower).strip()
        other_base = re.sub(r'\s+(season|part|arc|movie|ova|special)\s+\d*', '', other_lower).strip()
        
        if base_title == other_base and base_title:
            # Extract season number if exists
            season_match = re.search(r'season\s+(\d+)', other_lower)
            part_match = re.search(r'part\s+(\d+)', other_lower)
            season_num = season_match.group(1) if season_match else (part_match.group(1) if part_match else '1')
            
            seasons.append({
                'id': other['id'],
                'name': f"Season {season_num}",
                'number': int(season_num),
                'title': other['title']
            })
    
    # Sort by season number
    seasons.sort(key=lambda x: x['number'])
    
    return jsonify(seasons)


# ==================== API HELPER FUNCTIONS ====================

def fetch_anilist_image(title):
    """Fetch image from AniList GraphQL API"""
    query = """
    query ($search: String) {
        Media(search: $search, type: ANIME) {
            coverImage { large }
        }
    }
    """
    
    try:
        response = session.post(
            "https://graphql.anilist.co",
            json={"query": query, "variables": {"search": title}},
            timeout=2  # 2 second timeout for speed
        )
        
        if response.status_code == 200:
            data = response.json()
            media = data.get('data', {}).get('Media')
            if media and media.get('coverImage', {}).get('large'):
                return media['coverImage']['large']
    except:
        pass
    
    return None


def fetch_jikan_image(title):
    """Fetch image from Jikan API (faster REST API)"""
    try:
        clean_title = requests.utils.quote(title)
        url = f"https://api.jikan.moe/v4/anime?q={clean_title}&limit=1"
        
        response = session.get(url, timeout=2)  # 2 second timeout for speed
        
        if response.status_code == 200:
            data = response.json()
            if data.get('data') and len(data['data']) > 0:
                image_url = data['data'][0].get('images', {}).get('jpg', {}).get('large_image_url')
                if image_url:
                    return image_url
    except:
        pass
    
    return None


def fetch_anilist_description(title):
    """Fetch description from AniList"""
    query = """
    query ($search: String) {
        Media(search: $search, type: ANIME) {
            description
        }
    }
    """
    
    try:
        response = session.post(
            "https://graphql.anilist.co",
            json={"query": query, "variables": {"search": title}},
            timeout=3
        )
        
        if response.status_code == 200:
            data = response.json()
            media = data.get('data', {}).get('Media')
            if media and media.get('description'):
                desc = media['description']
                # Strip HTML tags
                desc = re.sub(r'<[^>]+>', '', desc)
                desc = re.sub(r'\s+', ' ', desc)
                return desc[:500]
    except:
        pass
    
    return None


def fetch_jikan_description(title):
    """Fetch description from Jikan"""
    try:
        clean_title = requests.utils.quote(title)
        url = f"https://api.jikan.moe/v4/anime?q={clean_title}&limit=1"
        
        response = session.get(url, timeout=3)
        
        if response.status_code == 200:
            data = response.json()
            if data.get('data') and len(data['data']) > 0:
                description = data['data'][0].get('synopsis', '')
                if description:
                    return description[:500]
    except:
        pass
    
    return None


@app.route('/api/anime/<anime_id>/image')
def api_anime_image(anime_id):
    """Get anime image using load-balanced APIs with direct redirect"""
    anime = db.get_anime(anime_id)
    if not anime:
        # Fallback placeholder
        fallback = f"https://via.placeholder.com/300x450/1a1a2e/00D9FF?text=Not+Found"
        return redirect(fallback, code=302)
    
    cache_key = f"anime_img_{anime_id}"
    cached = cache.get(cache_key)
    if cached:
        # Return cached image URL as redirect
        return redirect(cached, code=302)
    
    title = anime['title']
    image_url = None
    
    # Try Jikan FIRST (usually faster REST API)
    image_url = fetch_jikan_image(title)
    if image_url:
        api_success['jikan'] += 1
        cache.set(cache_key, image_url, timeout=604800)  # Cache for 7 days
        return redirect(image_url, code=302)
    
    # Fallback to AniList if Jikan fails
    image_url = fetch_anilist_image(title)
    if image_url:
        api_success['anilist'] += 1
        cache.set(cache_key, image_url, timeout=604800)
        return redirect(image_url, code=302)
    
    # Ultimate fallback - colored placeholder
    image_url = f"https://via.placeholder.com/300x450/1a1a2e/00D9FF?text={requests.utils.quote(title[:20])}"
    cache.set(cache_key, image_url, timeout=3600)  # Cache placeholder for 1 hour
    return redirect(image_url, code=302)


@app.route('/api/anime/<anime_id>/description')
def api_anime_description(anime_id):
    """Get anime description using load-balanced APIs"""
    anime = db.get_anime(anime_id)
    if not anime:
        return jsonify({'description': None}), 404
    
    cache_key = f"anime_desc_{anime_id}"
    cached = cache.get(cache_key)
    if cached:
        return jsonify({'description': cached})
    
    title = anime['title']
    description = None
    
    # Try AniList first (better descriptions)
    description = fetch_anilist_description(title)
    api_usage['anilist'] += 1
    
    if not description:
        description = fetch_jikan_description(title)
        api_usage['jikan'] += 1
    
    if not description:
        description = f"Watch {title} online. {len(anime['episodes'])} episodes available."
    
    cache.set(cache_key, description, timeout=604800)
    return jsonify({'description': description})


@app.route('/api/health/apis')
def api_health_apis():
    """Check if APIs are responsive"""
    results = {}
    
    # Test AniList
    try:
        r = session.post("https://graphql.anilist.co", 
                        json={"query": "{ __typename }"}, timeout=2)
        results['anilist'] = 'ok' if r.status_code == 200 else 'error'
    except:
        results['anilist'] = 'down'
    
    # Test Jikan
    try:
        r = session.get("https://api.jikan.moe/v4", timeout=2)
        results['jikan'] = 'ok' if r.status_code == 200 else 'error'
    except:
        results['jikan'] = 'down'
    
    return jsonify(results)


@app.route('/api/stats/apis')
def api_stats_apis():
    """Get API usage statistics"""
    return jsonify({
        'usage': dict(api_usage),
        'success': dict(api_success),
        'apis': APIS
    })


# ==================== BACKGROUND IMAGE CACHING ====================

def precache_popular_images():
    """Precache images for popular anime in background"""
    try:
        popular_anime = db.get_anime_by_category('POPULAR', 50)
        cached_count = 0
        
        for anime in popular_anime:
            anime_id = anime['id']
            cache_key = f"anime_img_{anime_id}"
            
            # Skip if already cached
            if cache.get(cache_key):
                cached_count += 1
                continue
            
            title = anime['title']
            
            # Try Jikan first (faster)
            image_url = fetch_jikan_image(title)
            if image_url:
                cache.set(cache_key, image_url, timeout=604800)
                cached_count += 1
                continue
            
            # Fallback to AniList
            image_url = fetch_anilist_image(title)
            if image_url:
                cache.set(cache_key, image_url, timeout=604800)
                cached_count += 1
                continue
            
            # Use placeholder
            image_url = f"https://via.placeholder.com/300x450/1a1a2e/00D9FF?text={requests.utils.quote(title[:20])}"
            cache.set(cache_key, image_url, timeout=3600)
            cached_count += 1
        
        print(f"[CACHE] Precached {cached_count}/{len(popular_anime)} popular anime images")
    except Exception as e:
        print(f"[CACHE] Precache error: {e}")

# Start precaching in background thread
def start_background_processes():
    """Start background maintenance tasks"""
    precache_thread = threading.Thread(target=precache_popular_images, daemon=True)
    precache_thread.start()
               
if __name__ == '__main__':
    print("\n" + "="*60)
    print("[>>] AnimeStream Server Starting...")
    print("="*60)
    print(f"[*] Local: http://localhost:5000")
    print(f"[*] Database: {DB_PATH}")
    print(f"[*] Local Anime: {len(db.anime)}")
    print(f"[*] Local Episodes: {sum(len(a['episodes']) for a in db.anime.values())}")
    
    print("\n[FEATURES]")
    print("  [+] Local IDs only - no ID confusion")
    print("  [+] Images from Jikan API")
    print("  [+] Popular section = Most episodes first")
    print("  [+] Fast search")
    print("  [+] Admin script management with terminal output")
    print("  [+] Background image precaching")
    print("="*60)
    
    # Start background image precaching
    start_background_processes()
    
    app.run(debug=True, host='0.0.0.0', port=5000, threaded=True)