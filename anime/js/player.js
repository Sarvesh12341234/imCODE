/**
 * AnimeStream - HLS Video Player
 * Handles HLS streaming, embed fallback, and caching
 */

class AnimePlayer {
    constructor(videoElement, options = {}) {
        this.video = videoElement;
        this.options = {
            debug: false,
            referer: 'https://9animetv.to/',
            ...options
        };
        this.hls = null;
        this.currentM3U8 = null;
        this.embedCheckInterval = null;
        this.statusCallbacks = [];
    }
    
    /**
     * Initialize the player
     */
    init() {
        this.addEventListeners();
        this.updateStatus('ready', 'Player ready');
    }
    
    /**
     * Add video event listeners
     */
    addEventListeners() {
        this.video.addEventListener('play', () => this.updateStatus('playing', '▶ Playing'));
        this.video.addEventListener('pause', () => this.updateStatus('loading', '⏸ Paused'));
        this.video.addEventListener('waiting', () => this.updateStatus('loading', '⏳ Buffering...'));
        this.video.addEventListener('error', (e) => this.handleVideoError(e));
    }
    
    /**
     * Update player status
     */
    updateStatus(status, message) {
        this.statusCallbacks.forEach(cb => cb(status, message));
        if (this.options.debug) console.log(`[Player] ${status}: ${message}`);
    }
    
    /**
     * Register status change callback
     */
    onStatusChange(callback) {
        this.statusCallbacks.push(callback);
    }
    
    /**
     * Handle video errors
     */
    handleVideoError(event) {
        console.error('Video error:', event);
        this.updateStatus('error', 'Video playback error');
    }
    
    /**
     * Load video from data_id
     */
    async loadFromDataId(dataId, server = 'Vidcloud', type = 'sub', episodeKey = null) {
        this.updateStatus('loading', 'Fetching episode source...');
        
        try {
            const url = `/api/episode/${dataId}?server=${server}&type=${type}&key=${episodeKey || dataId}`;
            const response = await fetch(url);
            const data = await response.json();
            
            if (!data.success) {
                throw new Error(data.error || 'Failed to load episode');
            }
            
            if (data.cached && data.m3u8) {
                this.updateStatus('cached', '✓ Using cached stream');
                this.playHLS(data.m3u8);
            } else if (data.embed_url) {
                this.updateStatus('loading', 'Loading embed player...');
                this.showEmbed(data.embed_url);
                this.waitForCache(dataId, server, type, episodeKey || dataId);
            } else {
                throw new Error('No video source available');
            }
            
        } catch (error) {
            console.error('Load error:', error);
            this.updateStatus('error', error.message);
            this.showError(error.message);
        }
    }
    
    /**
     * Play HLS stream
     */
    playHLS(m3u8Url) {
        this.currentM3U8 = m3u8Url;
        
        // Clean up existing HLS instance
        if (this.hls) {
            this.hls.destroy();
            this.hls = null;
        }
        
        // Check if browser supports HLS.js
        if (Hls.isSupported()) {
            this.hls = new Hls({
                debug: this.options.debug,
                enableWorker: true,
                lowLatencyMode: true,
                maxBufferLength: 30,
                xhrSetup: (xhr, url) => {
                    xhr.setRequestHeader('Referer', this.options.referer);
                    xhr.setRequestHeader('Origin', 'https://9animetv.to');
                }
            });
            
            this.hls.loadSource(m3u8Url);
            this.hls.attachMedia(this.video);
            
            this.hls.on(Hls.Events.MANIFEST_PARSED, () => {
                this.updateStatus('playing', '▶ Playing');
                this.video.play().catch(e => console.log('Auto-play prevented:', e));
            });
            
            this.hls.on(Hls.Events.ERROR, (event, data) => {
                if (data.fatal) {
                    switch (data.type) {
                        case Hls.ErrorTypes.NETWORK_ERROR:
                            this.updateStatus('error', 'Network error, retrying...');
                            this.hls.startLoad();
                            break;
                        case Hls.ErrorTypes.MEDIA_ERROR:
                            this.updateStatus('error', 'Media error, recovering...');
                            this.hls.recoverMediaError();
                            break;
                        default:
                            this.updateStatus('error', 'Playback error');
                            break;
                    }
                }
            });
            
        } else if (this.video.canPlayType('application/vnd.apple.mpegurl')) {
            // Native HLS support (Safari)
            this.video.src = m3u8Url;
            this.video.addEventListener('loadedmetadata', () => {
                this.updateStatus('playing', '▶ Playing');
                this.video.play();
            });
        } else {
            this.updateStatus('error', 'HLS not supported in this browser');
        }
    }
    
    /**
     * Show embed iframe as fallback
     */
    showEmbed(embedUrl) {
        const container = this.video.parentElement;
        const iframe = document.createElement('iframe');
        iframe.src = embedUrl + '&_debug=true';
        iframe.allowFullscreen = true;
        iframe.style.width = '100%';
        iframe.style.height = '100%';
        iframe.style.border = 'none';
        
        // Hide video and show iframe
        this.video.style.display = 'none';
        container.appendChild(iframe);
        this.currentIframe = iframe;
    }
    
    /**
     * Wait for M3U8 to be cached
     */
    waitForCache(dataId, server, type, episodeKey) {
        let attempts = 0;
        const maxAttempts = 12; // 60 seconds max
        
        this.embedCheckInterval = setInterval(async () => {
            attempts++;
            
            try {
                const url = `/api/episode/${dataId}?server=${server}&type=${type}&key=${episodeKey}`;
                const response = await fetch(url);
                const data = await response.json();
                
                if (data.cached && data.m3u8) {
                    // Found cached M3U8, switch from embed to HLS
                    clearInterval(this.embedCheckInterval);
                    this.updateStatus('cached', '✓ Stream cached, switching to HLS');
                    
                    // Remove iframe
                    if (this.currentIframe) {
                        this.currentIframe.remove();
                        this.currentIframe = null;
                    }
                    
                    // Show video again
                    this.video.style.display = 'block';
                    this.playHLS(data.m3u8);
                    
                } else if (attempts >= maxAttempts) {
                    clearInterval(this.embedCheckInterval);
                    this.updateStatus('loading', 'Using embed player');
                }
                
            } catch (error) {
                console.error('Cache check error:', error);
            }
        }, 5000);
    }
    
    /**
     * Show error message
     */
    showError(message) {
        const container = this.video.parentElement;
        const errorDiv = document.createElement('div');
        errorDiv.className = 'error-message';
        errorDiv.innerHTML = `
            <div style="text-align: center; padding: 50px; color: white;">
                <h3>❌ Playback Error</h3>
                <p>${message}</p>
                <button onclick="location.reload()" style="background: #2ecc71; border: none; padding: 10px 20px; border-radius: 8px; cursor: pointer;">Retry</button>
            </div>
        `;
        container.appendChild(errorDiv);
    }
    
    /**
     * Destroy player and cleanup
     */
    destroy() {
        if (this.embedCheckInterval) {
            clearInterval(this.embedCheckInterval);
        }
        if (this.hls) {
            this.hls.destroy();
            this.hls = null;
        }
        if (this.currentIframe) {
            this.currentIframe.remove();
            this.currentIframe = null;
        }
    }
}

// Export for use in HTML
if (typeof module !== 'undefined' && module.exports) {
    module.exports = AnimePlayer;
}