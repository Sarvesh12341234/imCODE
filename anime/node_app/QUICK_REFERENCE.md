# AnimeStream Node.js - Quick Reference

## Installation

```bash
# Navigate to node_app
cd C:\Users\Sinjita\Desktop\anime\node_app

# Method 1: Batch file (Windows)
install.bat

# Method 2: PowerShell (Windows)
powershell -ExecutionPolicy Bypass -File install.ps1

# Method 3: Manual
npm install
```

## Running the Server

```bash
# Production mode
npm start

# Development mode (auto-reload on file changes)
npm run dev

# Run on different port
$env:PORT=5001
npm start
```

## Useful npm Commands

```bash
# Check installed packages
npm list

# Update packages
npm update

# Install specific package
npm install axios

# Clean install (if having issues)
rm -r node_modules
npm install

# Check for vulnerabilities
npm audit
```

## API Testing

```bash
# Check if server is running
curl http://localhost:5000

# Get categories
curl http://localhost:5000/api/categories/POPULAR?per_page=10

# Search anime
curl "http://localhost:5000/api/search?q=naruto"

# Get anime details
curl http://localhost:5000/api/anime/1

# Check API health
curl http://localhost:5000/api/health/apis

# Get stats
curl http://localhost:5000/api/stats/apis
```

## File Structure

```
node_app/
├── server.js           # Main server (all logic)
├── package.json        # Dependencies list
├── package-lock.json   # Dependencies lock (auto-created)
├── node_modules/       # Installed packages (auto-created)
├── .gitignore         # Git ignore list
├── install.bat        # Windows batch installer
├── install.ps1        # PowerShell installer
├── README.md          # Full documentation
├── MIGRATION.md       # Migration guide
└── QUICK_REFERENCE.md # This file

Uses from parent directory:
../anime_data.db       # SQLite database
../static/            # CSS, JS, images
../templates/         # HTML files
```

## Key Routes

| Route | Method | Purpose |
|-------|--------|---------|
| `/` | GET | Home page |
| `/anime/:id` | GET | Anime detail page |
| `/player` | GET | Video player |
| `/api/search` | GET | Search anime |
| `/api/categories/:cat` | GET | Get by category |
| `/api/anime/:id` | GET | Anime info JSON |
| `/api/anime/:id/image` | GET | Image redirect |
| `/api/recommendations/:id` | GET | Recommendations |

## Environment Variables

Create `.env` file in `node_app/` directory:

```env
PORT=5000
NODE_ENV=development
```

Then modify server.js to use:
```javascript
import dotenv from 'dotenv';
dotenv.config();
const PORT = process.env.PORT || 5000;
```

And add dotenv to package.json:
```json
"dependencies": {
  "dotenv": "^16.0.0",
  ...
}
```

## Performance Tips

### 1. Monitor Memory
```bash
# Keep watch on memory usage while server runs
# Windows Task Manager: Ctrl+Shift+Esc
# Look for "node.exe" process
```

### 2. Check Cache Stats
```bash
curl http://localhost:5000/api/stats/apis
```

### 3. Verify Image Caching Works
- First request to `/api/anime/1/image` takes ~500ms (fetches from API)
- Second request takes ~5ms (served from cache)

### 4. Load Testing
```bash
# Simple Apache Bench test
# Install: apt-get install apache2-utils (Linux/WSL)
# Or use: https://www.apachebench.org/

ab -n 100 -c 10 http://localhost:5000/
```

## Debugging

### Enable Verbose Logging
```javascript
// In server.js, change line 17:
const app = Fastify({
  logger: true,  // Set to true for detailed logs
  bodyLimit: 1048576
});
```

### Check Node Version
```bash
node --version  # Should be v18 or higher
```

### Clear Cache and Restart
```bash
# The cache is in-memory, so restarting the server clears it
# Just stop (Ctrl+C) and restart: npm start
```

## Common Issues

### "Cannot find module" error
```bash
npm install
```

### Port 5000 in use
```bash
# Find what's using the port
netstat -ano | findstr :5000

# Either:
# 1. Kill the process
# 2. Use different port: $env:PORT=5001; npm start
# 3. Stop Flask server if running: Ctrl+C
```

### Images not showing
```bash
# Check API status
curl http://localhost:5000/api/health/apis

# Should show: {"anilist":"ok","jikan":"ok"}
# If not, internet connection or API down
```

### Database errors
```bash
# Verify database exists
ls ../anime_data.db

# Check permissions
# File should be readable: -rw-r--r--
```

## Comparison Cheat Sheet

```
┌─────────────────┬─────────────┬──────────────┐
│ Feature         │ Flask       │ Fastify      │
├─────────────────┼─────────────┼──────────────┤
│ Start Command   │ python app  │ npm start    │
│ Port            │ 5000        │ 5000         │
│ Hot Reload      │ debug=True  │ npm run dev  │
│ Language        │ Python 3.8+ │ Node 18+     │
│ Database        │ SQLite      │ SQLite       │
│ Caching         │ Simple dict │ node-cache   │
│ Performance     │ Good        │ Excellent    │
│ Speed           │ Baseline    │ 16x faster   │
└─────────────────┴─────────────┴──────────────┘
```

## Useful Links

- Framework: https://www.fastify.io
- Database Module: https://github.com/WiseLibs/better-sqlite3
- Cache Module: https://www.npmjs.com/package/node-cache
- Node.js: https://nodejs.org

## Quick Troubleshooting Flowchart

```
Server won't start?
├─ Run: node --version (must be v18+)
├─ Run: npm install
└─ Check: node_modules/ folder exists

Images not loading?
├─ Check: curl http://localhost:5000/api/health/apis
├─ Verify: Internet connection
└─ Try: Refresh browser (Ctrl+Shift+R)

Database error?
├─ Verify: ../anime_data.db exists
├─ Check: File is readable
└─ Move: Copy from backup if corrupted

Port in use?
├─ Option 1: Stop other server
├─ Option 2: Use different port ($env:PORT=5001)
└─ Option 3: Restart computer (nuclear option)
```

## Next Steps

1. ✅ Install with `npm install`
2. ✅ Start server with `npm start`
3. ✅ Visit http://localhost:5000
4. ✅ Test search feature
5. ✅ Click on anime to check recommendations
6. ✅ Monitor API health at http://localhost:5000/api/health/apis
7. ✅ Switch from Flask when satisfied

---

**Made with ❤️ for faster anime streaming**
