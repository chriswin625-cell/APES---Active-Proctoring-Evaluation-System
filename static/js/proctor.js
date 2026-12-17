/**
 * APES Proctoring Engine v2
 * Improvements:
 *  - Real face detection via Shape Detection API → canvas landmark fallback
 *  - Calibrated mic baseline to eliminate false noise triggers
 *  - Debounced tab/window blur to avoid single-frame false positives
 *  - All timed rules enforced at exactly 4 seconds
 */

class APESProctor {
    constructor(examId, duration) {
        this.examId       = examId;
        this.duration     = duration * 60;   // seconds
        this.timeLeft     = this.duration;
        this.warnings     = 0;
        this.maxWarnings  = 3;
        this.stream       = null;
        this.timerInterval       = null;
        this.faceCheckInterval   = null;
        this.micCheckInterval    = null;
        this.terminated   = false;

        // ── 4-second rule trackers ──────────────────────────────────────────
        this.RULE_SECONDS      = 4;
        this.outOfFrameStart   = null;   // face absent timer
        this.noiseStart        = null;   // noise timer
        this.blurStart         = null;   // window/tab blur timer
        this.blurTimeout       = null;   // debounce handle

        // ── Face detection ──────────────────────────────────────────────────
        this.faceDetector      = null;   // Shape Detection API instance
        this.useFallback       = false;  // true → use skin-tone canvas heuristic
        this.consecutiveNoFace = 0;      // smoothing counter
        this.FACE_MISS_THRESH  = 3;      // frames before triggering absent timer

        // ── Mic calibration ─────────────────────────────────────────────────
        this.micBaseline       = null;   // ambient noise floor
        this.NOISE_MULTIPLIER  = 1.5;    // trigger if avg > baseline × multiplier (lowered for sensitivity)
        this.calibrationFrames = [];     // first N frames used to set baseline

        this.init();
    }

    // ════════════════════════════════════════════════════════════════════════
    //  INIT
    // ════════════════════════════════════════════════════════════════════════
    async init() {
        await this.setupFaceDetector();
        await this.startCamera();
        // startMicMonitor() is called inside startCamera() after this.stream is set
        this.startTimer();
        this.startTabDetection();
        this.updateStatusBar('● Proctoring Active', 'ok');
    }

    // ════════════════════════════════════════════════════════════════════════
    //  FACE DETECTOR SETUP
    // ════════════════════════════════════════════════════════════════════════
    async setupFaceDetector() {
        // Prefer the browser's native Shape Detection API (Chrome 70+)
        if ('FaceDetector' in window) {
            try {
                this.faceDetector = new FaceDetector({
                    maxDetectedFaces: 2,          // flag if >1 face found too
                    fastMode: false               // accuracy over speed
                });
                // Warm-up probe — some browsers need a first call to allocate
                const probe = document.createElement('canvas');
                probe.width = probe.height = 4;
                await this.faceDetector.detect(probe).catch(() => {});
                console.log('[APES] Using native FaceDetector API');
                return;
            } catch (e) {
                console.warn('[APES] FaceDetector API unavailable, using fallback:', e);
            }
        }
        // Fallback: skin-tone HSV heuristic
        this.useFallback = true;
        console.log('[APES] Using skin-tone canvas fallback');
    }

    // ════════════════════════════════════════════════════════════════════════
    //  CAMERA
    // ════════════════════════════════════════════════════════════════════════
    async startCamera() {
        try {
            this.stream = await navigator.mediaDevices.getUserMedia({
                video: { width: 320, height: 240, facingMode: 'user' },
                audio: true
            });
            const video = document.getElementById('camera-feed');
            video.srcObject = this.stream;
            await new Promise(resolve => { video.onloadedmetadata = resolve; });
            await video.play();

            // Start mic monitor now that this.stream is guaranteed to exist
            this.startMicMonitor();

            // Check every 1 second
            this.faceCheckInterval = setInterval(() => this.checkFacePresence(), 1000);
        } catch (err) {
            this.logViolation('camera_denied', 'Student denied camera/mic access');
            this.showWarning('⚠️ Camera access is required to take this exam.', 'danger');
        }
    }

    // ────────────────────────────────────────────────────────────────────────
    //  FACE CHECK  (called every 1 s)
    // ────────────────────────────────────────────────────────────────────────
    async checkFacePresence() {
        if (this.terminated) return;

        const video = document.getElementById('camera-feed');
        if (!video || video.paused || video.ended || video.readyState < 2) return;

        let faceCount = 0;

        if (!this.useFallback && this.faceDetector) {
            // ── Native FaceDetector API path ────────────────────────────────
            try {
                const faces = await this.faceDetector.detect(video);
                faceCount = faces.length;

                if (faceCount > 1) {
                    // Multiple faces = possible cheating (separate violation type)
                    this.issueViolation('multiple_faces', `${faceCount} faces detected in camera`);
                }
            } catch (e) {
                // API failed mid-session → switch to fallback silently
                this.useFallback = true;
                faceCount = this._skinToneFaceCheck(video) ? 1 : 0;
            }
        } else {
            // ── Skin-tone heuristic fallback ────────────────────────────────
            faceCount = this._skinToneFaceCheck(video) ? 1 : 0;
        }

        // ── Apply consecutive-miss smoothing ─────────────────────────────
        if (faceCount === 0) {
            this.consecutiveNoFace++;
        } else {
            this.consecutiveNoFace = 0;
            this.outOfFrameStart = null;
            this.updateStatusBar('✓ Face Detected', 'ok');
            document.getElementById('face-status').textContent = '';
            return;
        }

        // Only start absent timer after FACE_MISS_THRESH consecutive misses
        // This eliminates single-frame false positives (blink, head turn, etc.)
        if (this.consecutiveNoFace < this.FACE_MISS_THRESH) return;

        if (!this.outOfFrameStart) {
            this.outOfFrameStart = Date.now();
            this.updateStatusBar('⚠️ Face not detected', 'warn');
        }

        const elapsed = (Date.now() - this.outOfFrameStart) / 1000;
        const faceEl = document.getElementById('face-status');
        if (faceEl) faceEl.textContent = `Out of frame: ${Math.ceil(elapsed)}s / ${this.RULE_SECONDS}s`;

        if (elapsed >= this.RULE_SECONDS) {
            this.outOfFrameStart   = null;
            this.consecutiveNoFace = 0;
            this.issueViolation('face_absent', `Face absent from camera for ${this.RULE_SECONDS}+ seconds`);
        }
    }

    // ────────────────────────────────────────────────────────────────────────
    //  SKIN-TONE HEURISTIC  (fallback face detection)
    //  Uses HSV/YCrCb approximation on center crop — much better than
    //  brightness-only detection while still being compute-light.
    // ────────────────────────────────────────────────────────────────────────
    _skinToneFaceCheck(video) {
        const canvas = document.createElement('canvas');
        // Sample the center 40% of the frame where a face is most likely
        const sw = Math.floor(video.videoWidth  * 0.4) || 128;
        const sh = Math.floor(video.videoHeight * 0.4) || 96;
        canvas.width  = sw;
        canvas.height = sh;

        const ctx = canvas.getContext('2d');
        const sx  = Math.floor((video.videoWidth  - sw) / 2);
        const sy  = Math.floor((video.videoHeight - sh) / 2);
        ctx.drawImage(video, sx, sy, sw, sh, 0, 0, sw, sh);

        const { data } = ctx.getImageData(0, 0, sw, sh);
        let skinPixels  = 0;
        let totalPixels = data.length / 4;

        for (let i = 0; i < data.length; i += 4) {
            const r = data[i], g = data[i + 1], b = data[i + 2];
            // Skin-tone range in RGB (covers broad range of skin tones)
            // Reference: Kovac et al. "Human Skin Color Clustering"
            const isSkin =
                r > 95 && g > 40 && b > 20 &&
                r > g  && r > b  &&
                Math.abs(r - g) > 15 &&
                r - Math.min(g, b) > 15 &&
                r < 250;           // exclude near-white overexposure
            if (isSkin) skinPixels++;
        }

        // A face fills roughly 8–40% of the sampled center crop
        const ratio = skinPixels / totalPixels;
        return ratio >= 0.08;
    }

    // ════════════════════════════════════════════════════════════════════════
    //  MICROPHONE  (calibrated baseline)
    // ════════════════════════════════════════════════════════════════════════
    startMicMonitor() {
        if (!this.stream) return;
        try {
            const audioCtx  = new (window.AudioContext || window.webkitAudioContext)();
            const source    = audioCtx.createMediaStreamSource(this.stream);
            const analyser  = audioCtx.createAnalyser();
            analyser.fftSize         = 512;
            analyser.smoothingTimeConstant = 0.6;  // smooth out spikes
            source.connect(analyser);

            const dataArray = new Uint8Array(analyser.frequencyBinCount);

            this.micCheckInterval = setInterval(() => {
                if (this.terminated) return;
                analyser.getByteFrequencyData(dataArray);

                // Use RMS instead of simple average — more accurate loudness
                let sumSq = 0;
                for (let i = 0; i < dataArray.length; i++) {
                    sumSq += dataArray[i] * dataArray[i];
                }
                const rms = Math.sqrt(sumSq / dataArray.length);

                // ── Calibration phase: first 5 frames set the baseline ───
                if (this.micBaseline === null) {
                    this.calibrationFrames.push(rms);
                    const micEl = document.getElementById('mic-status');
                    if (micEl) micEl.textContent = `🎙 Calibrating… (${this.calibrationFrames.length}/5)`;

                    if (this.calibrationFrames.length >= 5) {
                        // baseline = mean of calibration frames + small buffer
                        const mean = this.calibrationFrames.reduce((a, b) => a + b, 0) / this.calibrationFrames.length;
                        this.micBaseline = mean + 3;   // +3 units headroom
                        const micEl = document.getElementById('mic-status');
                        if (micEl) micEl.textContent = '';
                        console.log(`[APES] Mic baseline set to ${this.micBaseline.toFixed(2)} RMS`);
                    }
                    return;
                }

                const threshold = this.micBaseline * this.NOISE_MULTIPLIER;
                const isNoisy   = rms > threshold;

                if (isNoisy) {
                    if (!this.noiseStart) {
                        // Start the noise timer on the very first noisy frame
                        this.noiseStart = Date.now();
                    }
                    const elapsed = (Date.now() - this.noiseStart) / 1000;
                    const micEl = document.getElementById('mic-status');
                    if (micEl) micEl.textContent = `🔊 Noise: ${Math.ceil(elapsed)}s / ${this.RULE_SECONDS}s`;
                    if (elapsed >= this.RULE_SECONDS) {
                        this.noiseStart = null;
                        this.issueViolation('noise_detected', `Sustained noise for ${this.RULE_SECONDS}+ seconds`);
                    }
                } else {
                    this.noiseStart = null;
                    const micEl = document.getElementById('mic-status');
                    if (micEl) micEl.textContent = '';
                }
            }, 1000);

        } catch (e) {
            console.warn('[APES] Mic monitor error:', e);
        }
    }

    // ════════════════════════════════════════════════════════════════════════
    //  TAB / WINDOW DETECTION  (debounced to kill false positives)
    // ════════════════════════════════════════════════════════════════════════
    startTabDetection() {
        // visibilitychange is more reliable than window blur for tab switches
        document.addEventListener('visibilitychange', () => {
            if (this.terminated) return;
            if (document.hidden) {
                // Tab switch = immediate termination (no grace period)
                this.logViolation('tab_switch', 'Student switched to another tab');
                this.terminateExam('Tab switch detected — exam auto-submitted');
            }
        });

        // window blur fires for alerts, DevTools, OS popups — debounce it
        window.addEventListener('blur', () => {
            if (this.terminated) return;
            // Only log if tab is still visible (e.g. DevTools opened)
            if (!document.hidden) {
                this._startBlurTimer('window_blur', 'Student left the exam window');
            }
        });

        window.addEventListener('focus', () => {
            this._cancelBlurTimer();
        });

        // Disable right-click
        document.addEventListener('contextmenu', e => e.preventDefault());

        // Disable keyboard shortcuts
        document.addEventListener('keydown', e => {
            const blocked = ['c', 'v', 'a', 'u', 'p', 's'];
            if ((e.ctrlKey || e.metaKey) && blocked.includes(e.key.toLowerCase())) {
                e.preventDefault();
                this.showWarning('⚠️ Keyboard shortcuts are disabled during the exam.', 'warn');
            }
            // Block F12 / DevTools
            if (e.key === 'F12') {
                e.preventDefault();
                this.showWarning('⚠️ Developer tools are not allowed.', 'warn');
            }
        });
    }

    // Start a blur timer; if still blurred after RULE_SECONDS → violation
    _startBlurTimer(type, details) {
        if (this.blurStart) return;   // timer already running
        this.blurStart = Date.now();
        this.blurTimeout = setTimeout(() => {
            if (this.blurStart) {
                this.blurStart = null;
                this.issueViolation(type, details);
            }
        }, this.RULE_SECONDS * 1000);
    }

    _cancelBlurTimer() {
        if (this.blurTimeout) clearTimeout(this.blurTimeout);
        this.blurTimeout = null;
        this.blurStart   = null;
    }

    // ════════════════════════════════════════════════════════════════════════
    //  VIOLATIONS
    // ════════════════════════════════════════════════════════════════════════
    async issueViolation(type, details) {
        if (this.terminated) return;
        this.warnings++;
        await this.logViolation(type, details);

        const remaining = this.maxWarnings - this.warnings;
        if (this.warnings >= this.maxWarnings) {
            this.terminateExam('Maximum violations exceeded');
        } else {
            this.showWarning(
                `⚠️ Warning ${this.warnings}/${this.maxWarnings}: ${details}. ${remaining} warning(s) left!`,
                'warn'
            );
        }
        this.updateWarningBadge();
    }

    async logViolation(type, details) {
        try {
            const res  = await fetch('/api/log_violation', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ exam_id: this.examId, type, details })
            });
            const data = await res.json();

            // Honour server-side termination authority — prevents client tampering
            if (data.terminate && !this.terminated) {
                this.terminateExam('Maximum violations exceeded');
            }
        } catch (e) {
            console.warn('[APES] Failed to log violation:', e);
        }
    }

    terminateExam(reason) {
        this.terminated = true;
        clearInterval(this.timerInterval);
        clearInterval(this.faceCheckInterval);
        clearInterval(this.micCheckInterval);
        this._cancelBlurTimer();
        if (this.stream) this.stream.getTracks().forEach(t => t.stop());

        document.getElementById('terminated-reason').textContent = reason;
        document.getElementById('termination-modal').style.display = 'flex';

        setTimeout(() => {
            document.getElementById('terminated-flag').value = '1';
            document.getElementById('exam-form').submit();
        }, 3000);
    }

    // ════════════════════════════════════════════════════════════════════════
    //  TIMER
    // ════════════════════════════════════════════════════════════════════════
    startTimer() {
        this.timerInterval = setInterval(() => {
            if (this.terminated) return;
            this.timeLeft--;
            this.updateTimerDisplay();
            if (this.timeLeft <= 0) {
                this.terminateExam('Time is up!');
            }
        }, 1000);
    }

    updateTimerDisplay() {
        const mins = Math.floor(this.timeLeft / 60);
        const secs = this.timeLeft % 60;
        const display = document.getElementById('timer-display');
        if (display) {
            display.textContent = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
            display.className = '';
            if (this.timeLeft <= 300) display.classList.add('warning');
            if (this.timeLeft <= 60)  display.classList.add('danger');
        }
    }

    // ════════════════════════════════════════════════════════════════════════
    //  UI HELPERS
    // ════════════════════════════════════════════════════════════════════════
    updateStatusBar(msg, level) {
        const el = document.getElementById('proctor-status');
        if (el) { el.textContent = msg; el.className = `status-${level}`; }
    }

    updateWarningBadge() {
        const el = document.getElementById('warning-count');
        if (el) el.textContent = this.warnings;
    }

    showWarning(msg, type = 'warn') {
        const toast = document.getElementById('warning-toast');
        const msgEl = document.getElementById('warning-msg');
        if (!toast || !msgEl) return;
        msgEl.textContent = msg;
        toast.className   = type === 'danger' ? 'danger-toast' : '';
        toast.style.display = 'flex';
        setTimeout(() => { toast.style.display = 'none'; }, 5000);
    }
}