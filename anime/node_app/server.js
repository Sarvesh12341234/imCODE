#!/usr/bin/env node
/**
 * AnimeStream - Fastify Server
 * Node.js port of the Flask application
 */

import Fastify from 'fastify';
import cors from '@fastify/cors';
import staticPlugin from '@fastify/static';
import axios from 'axios';
import initSqlJs from 'sql.js';
import NodeCache from 'node-cache';
import path from 'path';
import { fileURLToPath } from 'url';
import fs from 'fs';
import { spawn } from 'child_process';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// ==================== CONFIGURATION ====================
const PORT = 5000;
const DB_PATH = path.join(__dirname, '..', 'anime_data.db');
const STATIC_DIR = path.join(__dirname, '..', 'static');
const TEMPLATES_DIR = path.join(__dirname, '..', 'templates');

// ==================== FASTIFY SETUP ====================
const app = Fastify({
  logger: true,
  bodyLimit: 1048576 // 1MB
});

// Register plugins
await app.register(cors, { 
  origin: '*',
  credentials: false,
  methods: ['GET', 'POST', 'OPTIONS'],
  allowedHeaders: ['Content-Type', 'Accept']
});
await app.register(staticPlugin, {
  root: STATIC_DIR,
  prefix: '/static/'
});

// ==================== CACHE SETUP ====================
const cache = new NodeCache({ stdTTL: 604800 }); // 7 day default TTL for images

// API usage tracking and rate limiting with exponential backoff
const api_usage = { jikan: 0, anilist: 0, myanimelist: 0, kitsu: 0 };
const api_success = { jikan: 0, anilist: 0, myanimelist: 0, kitsu: 0 };
const api_failures = { jikan: 0, anilist: 0, myanimelist: 0, kitsu: 0 };
const api_rate_limited = { jikan: false, anilist: false, myanimelist: false, kitsu: false };
const api_rate_limit_reset = { jikan: 0, anilist: 0, myanimelist: 0, kitsu: 0 };
const api_backoff_multiplier = { jikan: 1, anilist: 1, myanimelist: 1, kitsu: 1 };

// In-memory image cache separate from general cache
const imageCache = new Map(); // { anime_title: { url, source, fetched_at } }

// ==================== DATABASE ====================
class Database_Manager {
  constructor(db) {
    this.db = db;
    this.anime = new Map();
    this.load();
  }

  load() {
    try {
      // Query the anime_metadata table first
      const metaStmt = this.db.prepare('SELECT * FROM anime_metadata');
      metaStmt.bind();
      
      const animeMap = new Map();
      
      while (metaStmt.step()) {
        const row = metaStmt.getAsObject();
        const anime_id = row.anime_id.toString();
        
        animeMap.set(anime_id, {
          id: anime_id,
          title: row.anime_title || 'Unknown',
          episode_count: row.episode_count || 0,
          image_url: row.image_url || null, // Will be populated by cache
          description: row.description || null, // Will be populated by cache
          episodes: []
        });
      }
      metaStmt.bind();
      
      // Now get episodes for each anime
      const episodeStmt = this.db.prepare('SELECT * FROM episodes ORDER BY anime_id');
      episodeStmt.bind();
      
      while (episodeStmt.step()) {
        const row = episodeStmt.getAsObject();
        const anime_id = row.anime_id.toString();
        
        if (animeMap.has(anime_id)) {
          let servers = {};
          try {
            servers = JSON.parse(row.servers || '{}');
          } catch (e) {
            servers = {};
          }
          
          animeMap.get(anime_id).episodes.push({
            episode_id: row.episode_id,
            episode: row.episode_number,
            anime_title: row.anime_title,
            servers: servers,
            status: row.status
          });
        }
      }
      episodeStmt.free();
      
      this.anime = animeMap;
      
      const totalEpisodes = Array.from(this.anime.values()).reduce((sum, a) => sum + (a.episodes.length || 0), 0);
      console.log(`[DB] Loaded ${this.anime.size} anime, ${totalEpisodes} episodes`);
    } catch (error) {
      console.error('[DB] Load error:', error.message);
    }
  }

  get_anime(id) {
    return this.anime.get(id.toString());
  }

  search(query) {
    const q = query.toLowerCase();
    const results = [];
    
    for (const anime of this.anime.values()) {
      if (anime.title.toLowerCase().includes(q)) {
        results.push({
          id: anime.id,
          title: anime.title,
          episodes: anime.episodes.length
        });
      }
      if (results.length >= 50) break;
    }
    
    return results;
  }

  get_anime_by_category(category, limit = 50) {
    // For now, return popular by episode count
    // In production, you'd have a category column in DB
    const sorted = Array.from(this.anime.values())
      .sort((a, b) => (b.episodes.length || 0) - (a.episodes.length || 0))
      .slice(0, limit);
    
    return sorted;
  }
}

let db = null;

// ==================== API HELPERS ====================

// Track which API to use (for balanced load distribution)
let apiRoundRobinIndex = 0;
const APIs = [
  'jikan',      // 0
  'anilist',    // 1
  'myanimelist', // 2
  'kitsu'       // 3
];

function getNextAPI() {
  const api = APIs[apiRoundRobinIndex % 4];
  apiRoundRobinIndex++;
  return api;
}

// Generate title variations for better API matching
function generateTitleVariations(title) {
  const variations = [title]; // Original title first
  
  // Clean title: remove special characters, normalize spaces
  let cleaned = title.replace(/[^\w\s]/g, ' ').replace(/\s+/g, ' ').trim();
  if (cleaned !== title) variations.push(cleaned);
  
  // Remove season indicators
  let noSeason = title.replace(/\s+(season|part|volume)\s*\d+/gi, '').trim();
  if (noSeason !== title && noSeason.length > 2) variations.push(noSeason);
  
  // Remove year
  let noYear = title.replace(/\s*\(\d{4}\)/g, '').trim();
  if (noYear !== title && noYear.length > 2) variations.push(noYear);
  
  // Remove TV/OVA/ONA
  let noType = title.replace(/\s*\(TV\)|\s*\(OVA\)|\s*\(ONA\)|\s*\(Movie\)/gi, '').trim();
  if (noType !== title && noType.length > 2) variations.push(noType);
  
  // Combine cleaning
  let combined = noSeason.replace(/\s*\(\d{4}\)/g, '').replace(/\s*\(TV\)|\s*\(OVA\)|\s*\(ONA\)|\s*\(Movie\)/gi, '').trim();
  if (combined !== title && combined.length > 2 && !variations.includes(combined)) variations.push(combined);
  
  // Limit to 5 variations to avoid too many API calls
  return variations.slice(0, 5);
}

async function fetch_myanimelist_image(title) {
  const now = Date.now();
  
  // Check if rate limited
  if (api_rate_limited.myanimelist && api_rate_limit_reset.myanimelist > now) {
    return null;
  }
  
  // If was rate limited before, wait longer each time
  if (api_rate_limited.myanimelist && api_rate_limit_reset.myanimelist <= now) {
    api_rate_limited.myanimelist = false;
    api_backoff_multiplier.myanimelist = Math.min(api_backoff_multiplier.myanimelist * 1.5, 10);
  }
  
  try {
    api_usage.myanimelist++;
    const encodedTitle = encodeURIComponent(title);
    const response = await axios.get(
      `https://api.myanimelist.net/v2/anime?query=${encodedTitle}&limit=1&fields=main_picture`,
      {
        headers: {
          'X-MAL-CLIENT-ID': 'fallback_client'
        },
        timeout: 3000
      }
    );
    
    if (response.status === 429) {
      api_rate_limited.myanimelist = true;
      const backoffTime = 60000 * api_backoff_multiplier.myanimelist;
      api_rate_limit_reset.myanimelist = now + backoffTime;
      console.warn(`[MYANIMELIST] Rate limited, backing off for ${Math.round(backoffTime / 1000)}s`);
      return null;
    }
    
    if (response.data?.data?.[0]?.main_picture?.large) {
      api_success.myanimelist++;
      api_rate_limited.myanimelist = false;
      api_backoff_multiplier.myanimelist = 1;
      return response.data.data[0].main_picture.large;
    }
  } catch (error) {
    api_failures.myanimelist++;
    if (error.response?.status === 429) {
      api_rate_limited.myanimelist = true;
      const backoffTime = 60000 * api_backoff_multiplier.myanimelist;
      api_rate_limit_reset.myanimelist = now + backoffTime;
      console.warn(`[MYANIMELIST] Rate limited (retry-after), backing off for ${Math.round(backoffTime / 1000)}s`);
    }
  }
  return null;
}

async function fetch_jikan_image(title) {
  const now = Date.now();
  
  // Check if rate limited and not yet reset
  if (api_rate_limited.jikan && api_rate_limit_reset.jikan > now) {
    return null;
  }
  
  // If was rate limited before, wait longer each time (exponential backoff)
  if (api_rate_limited.jikan && api_rate_limit_reset.jikan <= now) {
    api_rate_limited.jikan = false;
    api_backoff_multiplier.jikan = Math.min(api_backoff_multiplier.jikan * 1.5, 10);
  }
  
  try {
    api_usage.jikan++;
    const encodedTitle = encodeURIComponent(title);
    
    const response = await axios.get(
      `https://api.jikan.moe/v4/anime?q=${encodedTitle}&limit=1`,
      { timeout: 3000 }
    );
    
    if (response.status === 429) {
      // Rate limited - increase backoff
      api_rate_limited.jikan = true;
      const backoffTime = 60000 * api_backoff_multiplier.jikan;
      api_rate_limit_reset.jikan = now + backoffTime;
      console.warn(`[JIKAN] Rate limited, backing off for ${Math.round(backoffTime / 1000)}s`);
      return null;
    }
    
    if (response.data?.data?.[0]?.images?.jpg?.large_image_url) {
      api_success.jikan++;
      api_rate_limited.jikan = false;
      api_backoff_multiplier.jikan = 1; // Reset backoff on success
      return response.data.data[0].images.jpg.large_image_url;
    }
  } catch (error) {
    api_failures.jikan++;
    if (error.response?.status === 429) {
      api_rate_limited.jikan = true;
      const backoffTime = 60000 * api_backoff_multiplier.jikan;
      api_rate_limit_reset.jikan = now + backoffTime;
      console.warn(`[JIKAN] Rate limited (retry-after), backing off for ${Math.round(backoffTime / 1000)}s`);
    } else if (error.code === 'ECONNABORTED') {
      console.warn('[JIKAN] Timeout - API might be slow');
    }
  }
  return null;
}

async function fetch_anilist_image(title) {
  const now = Date.now();
  
  // Check if rate limited and not yet reset
  if (api_rate_limited.anilist && api_rate_limit_reset.anilist > now) {
    return null;
  }
  
  // If was rate limited before, wait longer each time
  if (api_rate_limited.anilist && api_rate_limit_reset.anilist <= now) {
    api_rate_limited.anilist = false;
    api_backoff_multiplier.anilist = Math.min(api_backoff_multiplier.anilist * 1.5, 10);
  }
  
  try {
    api_usage.anilist++;
    const query = `
      query ($search: String) {
        Media(search: $search, type: ANIME) {
          coverImage { large }
        }
      }
    `;
    
    const response = await axios.post(
      'https://graphql.anilist.co',
      { query, variables: { search: title } },
      { timeout: 3000 }
    );
    
    if (response.status === 429) {
      // Rate limited
      api_rate_limited.anilist = true;
      const backoffTime = 60000 * api_backoff_multiplier.anilist;
      api_rate_limit_reset.anilist = now + backoffTime;
      console.warn(`[ANILIST] Rate limited, backing off for ${Math.round(backoffTime / 1000)}s`);
      return null;
    }
    
    if (response.data?.data?.Media?.coverImage?.large) {
      api_success.anilist++;
      api_rate_limited.anilist = false;
      api_backoff_multiplier.anilist = 1; // Reset on success
      return response.data.data.Media.coverImage.large;
    }
  } catch (error) {
    api_failures.anilist++;
    if (error.response?.status === 429) {
      api_rate_limited.anilist = true;
      const backoffTime = 60000 * api_backoff_multiplier.anilist;
      api_rate_limit_reset.anilist = now + backoffTime;
      console.warn(`[ANILIST] Rate limited (retry-after), backing off for ${Math.round(backoffTime / 1000)}s`);
    } else if (error.code === 'ECONNABORTED') {
      console.warn('[ANILIST] Timeout - API might be slow');
    }
  }
  return null;
}

async function fetch_kitsu_image(title) {
  const now = Date.now();
  
  // Check if rate limited and not yet reset
  if (api_rate_limited.kitsu && api_rate_limit_reset.kitsu > now) {
    return null;
  }
  
  // If was rate limited before, wait longer each time
  if (api_rate_limited.kitsu && api_rate_limit_reset.kitsu <= now) {
    api_rate_limited.kitsu = false;
    api_backoff_multiplier.kitsu = Math.min(api_backoff_multiplier.kitsu * 1.5, 10);
  }
  
  try {
    api_usage.kitsu++;
    const encodedTitle = encodeURIComponent(title);
    
    const response = await axios.get(
      `https://kitsu.io/api/edge/anime?filter[text]=${encodedTitle}&limit=1`,
      { timeout: 3000 }
    );
    
    if (response.status === 429) {
      // Rate limited
      api_rate_limited.kitsu = true;
      const backoffTime = 60000 * api_backoff_multiplier.kitsu;
      api_rate_limit_reset.kitsu = now + backoffTime;
      console.warn(`[KITSU] Rate limited, backing off for ${Math.round(backoffTime / 1000)}s`);
      return null;
    }
    
    if (response.data?.data?.[0]?.attributes?.posterImage?.original) {
      api_success.kitsu++;
      api_rate_limited.kitsu = false;
      api_backoff_multiplier.kitsu = 1; // Reset on success
      return response.data.data[0].attributes.posterImage.original;
    } else if (response.data?.data?.[0]?.attributes?.posterImage?.large) {
      api_success.kitsu++;
      api_rate_limited.kitsu = false;
      api_backoff_multiplier.kitsu = 1;
      return response.data.data[0].attributes.posterImage.large;
    }
  } catch (error) {
    api_failures.kitsu++;
    if (error.response?.status === 429) {
      api_rate_limited.kitsu = true;
      const backoffTime = 60000 * api_backoff_multiplier.kitsu;
      api_rate_limit_reset.kitsu = now + backoffTime;
      console.warn(`[KITSU] Rate limited (retry-after), backing off for ${Math.round(backoffTime / 1000)}s`);
    } else if (error.code === 'ECONNABORTED') {
      console.warn('[KITSU] Timeout - API might be slow');
    }
  }
  return null;
}

// Balanced image fetching with caching and rate limit handling
async function fetch_image_balanced(title) {
  // Check in-memory cache first
  if (imageCache.has(title)) {
    const cached = imageCache.get(title);
    // Cache is now permanent - no expiration
    return { url: cached.url, source: cached.source };
  }
  
  // Try multiple title variations for better matching
  const titleVariations = generateTitleVariations(title);
  
  for (const titleVar of titleVariations) {
    if (imageCache.has(titleVar)) {
      const cached = imageCache.get(titleVar);
      return { url: cached.url, source: cached.source };
    }
  }
  
  const api = getNextAPI();
  let imageUrl = null;
  let source = null;
  
  // Try primary API with title variations
  let primaryFetcher;
  if (api === 'jikan') primaryFetcher = fetch_jikan_image;
  else if (api === 'anilist') primaryFetcher = fetch_anilist_image;
  else if (api === 'myanimelist') primaryFetcher = fetch_myanimelist_image;
  else if (api === 'kitsu') primaryFetcher = fetch_kitsu_image;
  
  for (const titleVar of titleVariations) {
    imageUrl = await primaryFetcher(titleVar);
    if (imageUrl) {
      source = api;
      break;
    }
  }
  
  // If primary API failed, try fallback APIs with all variations
  if (!imageUrl) {
    for (const titleVar2 of titleVariations) {
      if (!imageUrl) {
        imageUrl = await fetch_jikan_image(titleVar2);
        if (imageUrl) source = 'jikan';
      }
      if (!imageUrl) {
        imageUrl = await fetch_anilist_image(titleVar2);
        if (imageUrl) source = 'anilist';
      }
      if (!imageUrl) {
        imageUrl = await fetch_myanimelist_image(titleVar2);
        if (imageUrl) source = 'myanimelist';
      }
      if (!imageUrl) {
        imageUrl = await fetch_kitsu_image(titleVar2);
        if (imageUrl) source = 'kitsu';
      }
      if (imageUrl) break;
    }
  }
  
  // Cache the result (permanently)
  if (imageUrl) {
    imageCache.set(title, { url: imageUrl, source });
  } else {
    // Cache null for 1 hour to avoid repeated failed requests
    imageCache.set(title, { url: null, source: 'none' });
  }
  
  return { url: imageUrl, source: source || 'none' };
}

async function fetch_jikan_description(title) {
  try {
    const encodedTitle = encodeURIComponent(title);
    const response = await axios.get(
      `https://api.jikan.moe/v4/anime?q=${encodedTitle}&limit=1`,
      { timeout: 2000 }
    );
    
    if (response.data?.data?.[0]?.synopsis) {
      return response.data.data[0].synopsis.substring(0, 500);
    }
  } catch (error) {
    // Silent fail
  }
  return null;
}

async function fetch_anilist_description(title) {
  try {
    const query = `
      query ($search: String) {
        Media(search: $search, type: ANIME) {
          description
        }
      }
    `;
    
    const response = await axios.post(
      'https://graphql.anilist.co',
      { query, variables: { search: title } },
      { timeout: 2000 }
    );
    
    if (response.data?.data?.Media?.description) {
      let desc = response.data.data.Media.description;
      // Strip HTML tags
      desc = desc.replace(/<[^>]+>/g, '');
      desc = desc.replace(/\s+/g, ' ');
      return desc.substring(0, 500);
    }
  } catch (error) {
    // Silent fail
  }
  return null;
}

// ==================== HTTP ENDPOINTS ====================

// Static files and templates
app.get('/', async (req, reply) => {
  return reply.sendFile('index.html', TEMPLATES_DIR);
});

app.get('/anime/:anime_id', async (req, reply) => {
  const { anime_id } = req.params;
  
  // Read the template file
  const templatePath = path.join(TEMPLATES_DIR, 'anime.html');
  let html = fs.readFileSync(templatePath, 'utf-8');
  
  // Replace {{ anime_id }} with actual anime_id
  html = html.replace(/\{\{\s*anime_id\s*\}\}/g, anime_id);
  
  return reply.type('text/html').send(html);
});

app.get('/player', async (req, reply) => {
  const { id, anime_id, title, ep } = req.query;
  
  // Read the template file
  const templatePath = path.join(TEMPLATES_DIR, 'player_v2.html');
  let html = fs.readFileSync(templatePath, 'utf-8');
  
  // Replace template variables
  html = html.replace(/\{\{\s*episode_id\s*\}\}/g, id || '');
  html = html.replace(/\{\{\s*anime_id\s*\}\}/g, anime_id || '');
  html = html.replace(/\{\{\s*title\s*\|\s*safe\s*\}\}/g, title || 'Unknown');
  html = html.replace(/\{\{\s*episode\s*\}\}/g, ep || '1');
  
  return reply.type('text/html').send(html);
});

// ==================== API ROUTES ====================

app.get('/api/categories/:category', async (req, reply) => {
  const { category } = req.params;
  const per_page = req.query.per_page ? parseInt(req.query.per_page) : 50;
  
  const all_anime = db.get_anime_by_category(category.toUpperCase(), per_page);
  
  const results = all_anime.map(anime => ({
    id: anime.id,
    local_id: anime.id,
    title: {
      romaji: anime.title,
      english: anime.title,
      native: anime.title
    },
    episodes: anime.episodes.length,
    local_episode_count: anime.episodes.length,
    has_local_episodes: true,
    coverImage: { large: null, medium: null },
    cover_image: null,
    description: `${anime.episodes.length} episodes available`,
    averageScore: null,
    genres: [],
    format: 'TV',
    status: 'Ongoing',
    views: 0
  }));
  
  return reply.send(results);
});

app.get('/api/search', async (req, reply) => {
  const { q } = req.query;
  if (!q) return reply.send([]);
  
  const results = db.search(q);
  
  const formatted = await Promise.all(results.map(async (result) => {
    // Try to get image from cache
    let searchImageUrl = null;
    if (imageCache.has(result.title)) {
      const cached = imageCache.get(result.title);
      searchImageUrl = cached.url;
    }
    
    // If not cached, try a quick fetch (non-blocking for search performance)
    if (!searchImageUrl) {
      // Quick check with timeout
      const quickFetch = async () => {
        try {
          const res = await fetch_image_balanced(result.title);
          return res.url;
        } catch (e) {
          return null;
        }
      };
      // Don't await, let it run in background
      quickFetch().then(url => {
        if (url) {
          imageCache.set(result.title, { url, source: 'search' });
        }
      });
    }
    
    return {
      id: result.id,
      local_id: result.id,
      title: {
        romaji: result.title,
        english: result.title,
        native: result.title
      },
      episodes: result.episodes,
      local_episode_count: result.episodes,
      cover_image: searchImageUrl,
      coverImage: { large: searchImageUrl, medium: searchImageUrl },
      description: `${result.episodes} episodes available`,
      averageScore: null,
      genres: [],
      format: 'TV',
      status: 'Ongoing'
    };
  }));
  
  return reply.send(formatted);
});

app.get('/api/anime/:anime_id', async (req, reply) => {
  const { anime_id } = req.params;
  const anime = db.get_anime(anime_id);
  
  if (!anime) {
    return reply.code(404).send({ error: 'Anime not found' });
  }
  
  const episodes_with_audio = anime.episodes.map(ep => ({
    episode: ep.episode || ep.episode_id,
    episode_id: ep.episode_id,
    servers: ep.servers || {},
    dub: ep.servers?.dub && ep.servers.dub.length > 0,
    sub: ep.servers?.sub && ep.servers.sub.length > 0,
    audio_types: ((ep.servers?.sub?.length ? 'Sub' : '') + (ep.servers?.dub?.length ? ' + Dub' : '')).trim()
  }));
  
  // Try to get image URL from cache first
  let imageUrl = null;
  
  if (imageCache.has(anime.title)) {
    const cached = imageCache.get(anime.title);
    if (cached.url && cached.url !== 'null') {
      imageUrl = cached.url;
    }
  }
  
  // If not in cache, try to fetch immediately (blocking)
  if (!imageUrl) {
    try {
      const result = await fetch_image_balanced(anime.title);
      if (result.url && result.url !== 'null') {
        imageUrl = result.url;
      }
    } catch (error) {
      console.error(`[API] Error fetching image for ${anime.title}:`, error.message);
    }
  }
  
  // Try to get description from cache
  let description = null;
  const cacheKey = `desc_${anime_id}`;
  const cachedDesc = cache.get(cacheKey);
  
  if (cachedDesc) {
    description = cachedDesc;
  } else {
    // Fetch description asynchronously in background
    (async () => {
      try {
        let desc = await fetch_jikan_description(anime.title);
        if (!desc) {
          desc = await fetch_anilist_description(anime.title);
        }
        if (desc) {
          cache.set(cacheKey, desc, 604800);
        }
      } catch (e) {
        // Silent fail
      }
    })();
  }
  
  return reply.send({
    id: anime.id,
    title: {
      romaji: anime.title,
      english: anime.title,
      native: anime.title
    },
    episodes: anime.episodes.length,
    local_episodes: episodes_with_audio,
    has_local_episodes: true,
    coverImage: { 
      large: imageUrl || null,
      medium: imageUrl || null
    },
    bannerImage: null,
    description: description || `Watch ${anime.title} online with ${anime.episodes.length} episodes available`,
    format: 'TV',
    status: 'Ongoing',
    views: 0
  });
});

// Helper function to fetch actual embed URL from 9animetv.to
async function fetch_embed_url(data_id) {
  try {
    const headers = {
      'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
      'Referer': 'https://9animetv.to/',
      'X-Requested-With': 'XMLHttpRequest',
      'Accept': 'application/json',
      'Accept-Language': 'en-US,en;q=0.9',
      'Accept-Encoding': 'gzip, deflate, br',
    };
    
    const api_url = `https://9animetv.to/ajax/episode/sources?id=${data_id}`;
    const response = await axios.get(api_url, { headers, timeout: 5000 });
    
    if (response.status === 200 && response.data && response.data.link) {
      return response.data.link;
    }
  } catch (error) {
    console.error(`[EMBED] Error fetching URL for ${data_id}:`, error.message);
  }
  return null;
}

app.get('/api/episode/:episode_id', async (req, reply) => {
  const { episode_id } = req.params;
  const audio_type = req.query.audio || 'sub'; // 'sub' or 'dub'
  
  // Search through all anime for this episode
  for (const [anime_id, anime] of db.anime) {
    const episode = anime.episodes.find(ep => ep.episode_id === episode_id);
    
    if (episode) {
      const servers = episode.servers || {};
      
      // Get servers for requested audio type, fallback to available type
      let available_servers = servers[audio_type] || [];
      let actual_audio = audio_type;
      
      if (!available_servers || available_servers.length === 0) {
        // Try the other audio type
        if (audio_type === 'sub' && servers.dub && servers.dub.length > 0) {
          available_servers = servers.dub;
          actual_audio = 'dub';
        } else if (audio_type === 'dub' && servers.sub && servers.sub.length > 0) {
          available_servers = servers.sub;
          actual_audio = 'sub';
        }
      }
      
      if (!available_servers || available_servers.length === 0) {
        return reply.code(404).send({
          success: false,
          error: 'No servers available for this episode'
        });
      }
      
      // Try to get embed URL from first available server
      let embed_url = null;
      let used_server = null;
      
      for (const server_data of available_servers) {
        const data_id = typeof server_data === 'string' ? server_data : server_data.data_id;
        if (data_id) {
          try {
            embed_url = await fetch_embed_url(data_id);
            if (embed_url) {
              used_server = typeof server_data === 'string' ? 'default' : server_data.server || data_id;
              console.log(`[EMBED] Got URL from ${used_server}: ${embed_url.substring(0, 60)}...`);
              break;
            }
          } catch (err) {
            console.error(`[EMBED] Failed to fetch from server:`, err.message);
          }
        }
      }
      
      // Fallback: if we couldn't get embed URL, return direct data_id URL
      if (!embed_url && available_servers.length > 0) {
        const server_data = available_servers[0];
        const data_id = typeof server_data === 'string' ? server_data : server_data.data_id;
        if (data_id) {
          embed_url = `https://9animetv.to/ajax/episode/sources?id=${data_id}`;
        }
      }
      
      return reply.send({
        success: !!embed_url,
        episode_id: episode_id,
        anime_id: anime_id,
        episode_num: episode.episode,
        audio_type: actual_audio,
        embed_url: embed_url,
        error: embed_url ? null : 'Could not fetch embed URL'
      });
    }
  }
  
  return reply.code(404).send({
    success: false,
    error: `Episode ${episode_id} not found`
  });
});

app.get('/api/recommendations/:anime_id', async (req, reply) => {
  const { anime_id } = req.params;
  const anime = db.get_anime(anime_id);
  
  if (!anime) {
    return reply.code(404).send([]);
  }
  
  const title_words = new Set(anime.title.toLowerCase().split(/\s+/).filter(w => w.length > 3));
  const recommendations = [];
  
  // Find similar anime by title
  for (const [aid, other] of db.anime) {
    if (aid === anime_id) continue;
    
    const other_words = new Set(other.title.toLowerCase().split(/\s+/).filter(w => w.length > 3));
    
    if (title_words.size > 0 && other_words.size > 0) {
      const intersection = new Set([...title_words].filter(w => other_words.has(w)));
      const union = new Set([...title_words, ...other_words]);
      const similarity = intersection.size / union.size;
      
      if (similarity > 0.3) {
        recommendations.push({
          id: other.id,
          title: other.title,
          episodes: other.episodes.length
        });
      }
    }
  }
  
  recommendations.sort((a, b) => b.episodes - a.episodes);
  
  // If not enough, add popular anime
  if (recommendations.length < 12) {
    const popular = db.get_anime_by_category('POPULAR', 20);
    for (const p of popular) {
      if (p.id !== anime_id && !recommendations.find(r => r.id === p.id)) {
        recommendations.push({
          id: p.id,
          title: p.title,
          episodes: p.episodes.length
        });
        if (recommendations.length >= 12) break;
      }
    }
  }
  
  return reply.send(recommendations.slice(0, 12));
});

app.get('/api/anime/:anime_id/image', async (req, reply) => {
  const { anime_id } = req.params;
  const anime = db.get_anime(anime_id);
  
  if (!anime) {
    const fallback = 'https://via.placeholder.com/300x450/1a1a2e/888?text=Not+Found';
    reply.header('Cache-Control', 'public, max-age=3600');
    return reply.redirect(fallback);
  }
  
  const cache_key = `anime_img_${anime_id}`;
  const cached = cache.get(cache_key);
  
  if (cached) {
    reply.header('Cache-Control', 'public, max-age=604800');
    reply.header('X-Image-Source', 'cache');
    return reply.redirect(cached);
  }
  
  const title = anime.title;
  
  // Use balanced API loading (distributes load across 3 APIs)
  const result = await fetch_image_balanced(title);
  
  if (result.url) {
    // Track which API provided the image
    if (result.source === 'jikan') api_success.jikan++;
    else if (result.source === 'anilist') api_success.anilist++;
    
    cache.set(cache_key, result.url, 604800); // Cache for 7 days
    reply.header('Cache-Control', 'public, max-age=604800');
    reply.header('X-Image-Source', result.source);
    reply.header('Access-Control-Allow-Origin', '*');
    return reply.redirect(result.url);
  }
  
  // Ultimate fallback to placeholder
  const fallback_url = `https://via.placeholder.com/300x450/1a1a2e/888?text=${encodeURIComponent(title.substring(0, 20))}`;
  cache.set(cache_key, fallback_url, 3600); // Cache for 1 hour
  reply.header('Cache-Control', 'public, max-age=3600');
  return reply.redirect(fallback_url);
});

app.get('/api/anime/:anime_id/description', async (req, reply) => {
  const { anime_id } = req.params;
  const anime = db.get_anime(anime_id);
  
  if (!anime) {
    return reply.code(404).send({ description: null });
  }
  
  const cache_key = `anime_desc_${anime_id}`;
  const cached = cache.get(cache_key);
  
  if (cached) {
    return reply.send({ description: cached });
  }
  
  const title = anime.title;
  let description = null;
  
  // Try AniList first (better descriptions)
  description = await fetch_anilist_description(title);
  if (!description) {
    description = await fetch_jikan_description(title);
  }
  
  if (!description) {
    description = `Watch ${title} online. ${anime.episodes.length} episodes available.`;
  }
  
  cache.set(cache_key, description, 604800);
  return reply.send({ description });
});

app.get('/api/health/apis', async (req, reply) => {
  const now = Date.now();
  const results = { 
    anilist: 'unknown', 
    jikan: 'unknown',
    myanimelist: 'unknown',
    rate_limits: {
      anilist: api_rate_limited.anilist ? `Limited for ${Math.round((api_rate_limit_reset.anilist - now) / 1000)}s` : 'OK',
      jikan: api_rate_limited.jikan ? `Limited for ${Math.round((api_rate_limit_reset.jikan - now) / 1000)}s` : 'OK',
      myanimelist: api_rate_limited.myanimelist ? `Limited for ${Math.round((api_rate_limit_reset.myanimelist - now) / 1000)}s` : 'OK'
    }
  };
  
  try {
    const r = await axios.post(
      'https://graphql.anilist.co',
      { query: '{ __typename }' },
      { timeout: 2000 }
    );
    results.anilist = r.status === 200 ? 'ok' : 'error';
  } catch {
    results.anilist = 'down';
  }
  
  try {
    const r = await axios.get('https://api.jikan.moe/v4', { timeout: 2000 });
    results.jikan = r.status === 200 ? 'ok' : 'error';
  } catch {
    results.jikan = 'down';
  }
  
  return reply.send(results);
});

app.get('/api/stats/apis', async (req, reply) => {
  return reply.send({
    usage: api_usage,
    success: api_success,
    failures: api_failures,
    rate_limits: {
      jikan: api_rate_limited.jikan,
      anilist: api_rate_limited.anilist, 
      myanimelist: api_rate_limited.myanimelist,
      kitsu: api_rate_limited.kitsu
    },
    backoff_multipliers: api_backoff_multiplier,
    cache_size: imageCache.size,
    apis: [
      { name: 'jikan', type: 'rest', weight: 1 },
      { name: 'anilist', type: 'graphql', weight: 1 },
      { name: 'myanimelist', type: 'rest', weight: 0.5 },
      { name: 'kitsu', type: 'rest', weight: 1 }
    ]
  });
});

// ==================== ADMIN API ====================

app.post('/api/admin/start-script', async (req, reply) => {
  const scriptPath = path.join(__dirname, '..', 'send.py');
  
  try {
    const child = spawn('python', ['-u', scriptPath], {
      cwd: path.dirname(scriptPath),
      stdio: ['pipe', 'pipe', 'pipe']
    });
    
    global.scriptProcess = child;
    
    return reply.send({ success: true, message: 'Script started' });
  } catch (error) {
    return reply.code(500).send({ success: false, error: error.message });
  }
});

app.post('/api/admin/stop-script', async (req, reply) => {
  if (global.scriptProcess) {
    global.scriptProcess.kill();
    global.scriptProcess = null;
    return reply.send({ success: true, message: 'Script stopped' });
  }
  
  return reply.code(400).send({ success: false, error: 'No script running' });
});

app.get('/api/admin/script-status', async (req, reply) => {
  return reply.send({ running: global.scriptProcess ? true : false });
});

// ==================== BACKGROUND TASKS ====================

async function precache_popular_images() {
  try {
    const popular = db.get_anime_by_category('POPULAR', 200); // Get top 200, cache as many as possible
    let cached_count = 0;
    let newly_cached = 0;
    let skipped = 0;
    
    console.log('[CACHE] Starting precache of popular anime images...');
    console.log('[CACHE] Current state: Rate limits - Jikan:', api_rate_limited.jikan, 'AniList:', api_rate_limited.anilist);
    
    for (let i = 0; i < popular.length; i++) {
      const anime = popular[i];
      
      // Check if already in memory cache with valid image
      if (imageCache.has(anime.title)) {
        const cached = imageCache.get(anime.title);
        if (cached.url && cached.url !== 'null' && Date.now() - cached.fetched_at < 604800000) {
          cached_count++;
          continue;
        }
      }
      
      // Skip if an API is rate limited (don't hammer it)
      if (api_rate_limited.jikan && api_rate_limited.anilist && api_rate_limited.myanimelist) {
        console.log('[CACHE] All APIs are rate limited, pausing precache');
        skipped++;
        continue;
      }
      
      // Skip if most requests are failing
      const totalRequests = api_usage.jikan + api_usage.anilist + api_usage.myanimelist;
      const totalSuccess = api_success.jikan + api_success.anilist + api_success.myanimelist;
      if (totalRequests > 10 && totalSuccess < totalRequests * 0.3) {
        console.log('[CACHE] Success rate too low (30%), being cautious');
        break;
      }
      
      // Fetch using balanced API (will auto-cache in imageCache)
      const result = await fetch_image_balanced(anime.title);
      
      if (result.url && result.url !== 'null') {
        newly_cached++;
      } else {
        // Cache placeholder for failures to avoid repeated requests
        imageCache.set(anime.title, { 
          url: null,
          source: 'failed',
          fetched_at: Date.now()
        });
      }
      
      cached_count++;
      
      // Rate limit to avoid hammering APIs (slower on first run)
      // Add delay every 5 requests to be courteous to APIs
      if ((i + 1) % 5 === 0) {
        const delayMs = 2000 + Math.random() * 2000; // 2-4 seconds
        await new Promise(resolve => setTimeout(resolve, delayMs));
      } else {
        // Small delay between each request
        await new Promise(resolve => setTimeout(resolve, 200 + Math.random() * 300));
      }
    }
    
    console.log(`[CACHE] ✓ Precached ${cached_count}/${popular.length} anime (${newly_cached} newly, ${cached_count - newly_cached} cached, ${skipped} skipped)`);
    console.log(`[CACHE] In-memory cache contains ${imageCache.size} anime`);
    console.log(`[CACHE] API Stats - Jikan: ${api_success.jikan}/${api_usage.jikan}, AniList: ${api_success.anilist}/${api_usage.anilist}, MAL: ${api_success.myanimelist}/${api_usage.myanimelist}`);
  } catch (error) {
    console.error('[CACHE] Precache error:', error.message);
  }
}

function start_background_processes() {
  // Run precache every 30 minutes
  setInterval(() => precache_popular_images(), 30 * 60 * 1000);
  
  // Initial precache after 2 seconds
  setTimeout(() => precache_popular_images(), 2000);
}

// ==================== SERVER STARTUP ====================

async function start() {
  try {
    // Initialize SQL.js
    console.log('[*] Initializing SQLite database...');
    const SQL = await initSqlJs();
    
    // Read the database file
    if (!fs.existsSync(DB_PATH)) {
      console.error(`[ERROR] Database file not found: ${DB_PATH}`);
      process.exit(1);
    }
    
    const fileBuffer = fs.readFileSync(DB_PATH);
    const sqlDb = new SQL.Database(fileBuffer);
    db = new Database_Manager(sqlDb);
    
    console.log('\n' + '='.repeat(60));
    console.log('[>>] AnimeStream Server Starting (Node.js/Fastify)...');
    console.log('='.repeat(60));
    console.log(`[*] Local: http://localhost:${PORT}`);
    console.log(`[*] Database: ${DB_PATH}`);
    console.log(`[*] Local Anime: ${db.anime.size}`);
    const totalEpisodes = Array.from(db.anime.values()).reduce((sum, a) => sum + (a.episodes.length || 0), 0);
    console.log(`[*] Local Episodes: ${totalEpisodes}`);
    
    console.log('\n[FEATURES]');
    console.log('  [+] Local IDs only - no ID confusion');
    console.log('  [+] Images from Jikan/AniList APIs');
    console.log('  [+] Popular section = Most episodes first');
    console.log('  [+] Fast search');
    console.log('  [+] Admin script management');
    console.log('  [+] Background image precaching');
    console.log('='.repeat(60) + '\n');
    
    // Start background processes
    start_background_processes();
    
    // Start server
    await app.listen({ port: PORT, host: '0.0.0.0' });
    console.log(`✓ Server running on http://localhost:${PORT}`);
  } catch (error) {
    console.error('Failed to start server:', error);
    process.exit(1);
  }
}

// Start the server
start();

// Graceful shutdown
process.on('SIGTERM', () => {
  console.log('[*] SIGTERM received, shutting down gracefully...');
  app.close(() => process.exit(0));
});

process.on('SIGINT', () => {
  console.log('[*] SIGINT received, shutting down gracefully...');
  app.close(() => process.exit(0));
});
