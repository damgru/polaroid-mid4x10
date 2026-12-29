// Only called by the VIDEO action with an in-package VP9 fixture.
((encoded, debug = false, sampleWindow = false, control = false, playFirst = false, frameFirst = false, opus = false) => {
    const v = document.createElement('video');
    const canvas = document.createElement('canvas');
    canvas.width = v.width = 160;
    canvas.height = v.height = 96;
    const ctx = canvas.getContext('2d', {willReadFrequently: true});
    const colors = [[255,0,0], [0,255,0], [0,0,255], [255,255,0]];
    let state = 0, playing = false, previous = 0;
    let metadata = false, data = false, kick = false, firstTime = 0;
    window.midVideo = () => state;
    if (debug) {
        v.onloadedmetadata = () => { metadata = true; };
        window.midTrace = () => Number('1' + v.readyState + v.networkState +
                (+metadata) + (+data) + (+kick) + (+playing) + (v.error ? v.error.code : 0));
    }
    function fail(reason) {
        if (typeof state === 'number') state = reason;
    }
    function check(shift) {
        if (!ctx || v.videoWidth !== 160 || v.videoHeight !== 96 ||
            v.readyState < 2 || v.error || v.seeking) return false;
        ctx.clearRect(0, 0, 160, 96);
        ctx.drawImage(v, 0, 0);
        for (let i = 0; i < 4; i++) {
            const rgba = ctx.getImageData(40 + (i % 2) * 80, 24 + (i >> 1) * 48, 1, 1).data;
            if (rgba[3] !== 255 || !colors[(i + shift) % 4].every(
                    (c, j) => Math.abs(rgba[j] - c) <= 14)) return false;
        }
        return true;
    }
    let holding = false;
    const heldFirstFrame = () => v.paused && Number.isFinite(v.currentTime) &&
        v.currentTime >= firstTime && v.currentTime < 0.5 && !v.seeking && !v.error;
    if (sampleWindow) {
        v.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;object-fit:fill';
        if (control) {
            const fillsWindow = element => {
                const r = element.getBoundingClientRect();
                return r.width > 0 && r.height > 0 &&
                    Math.abs(r.left) <= 1 && Math.abs(r.top) <= 1 &&
                    Math.abs(r.width - window.innerWidth) <= 1 &&
                    Math.abs(r.height - window.innerHeight) <= 1 &&
                    document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 2) === element;
            };
            window.midControl = () => {
                if (!holding || state !== 2 || !heldFirstFrame()) return 'STATE';
                if (!fillsWindow(v)) return 'VIDEO_BOUNDS';
                holding = false;
                // Reuse the already checked pixels. Never redraw or resume the video.
                canvas.style.cssText = v.style.cssText;
                v.replaceWith(canvas);
                return fillsWindow(canvas) ? 'READY' : 'CANVAS_BOUNDS';
            };
        }
        window.midResume = () => {
            if (!holding || state !== 2 || !heldFirstFrame()) return false;
            holding = false;
            v.playbackRate = 1;
            v.play().catch(() => fail('play'));
            return true;
        };
    }
    v.muted = !opus;
    if (opus) {
        v.volume = 1;
        v.onvolumechange = () => {
            if (v.muted || v.volume !== 1) fail('audio');
        };
    }
    v.playsInline = true;
    v.preload = 'auto';
    v.onerror = () => fail('media');
    v.onseeking = () => fail('seek');
    function first() {
        if (state !== 0) return;
        firstTime = v.currentTime;
        // The first sample spans [0, 0.5) at 2 fps. Never seek or accept a later sample.
        if (!Number.isFinite(firstTime) || firstTime < 0 || firstTime >= 0.5 ||
            (!kick && (!v.paused || firstTime !== 0)) ||
            !Number.isFinite(v.duration) || Math.abs(v.duration - 4) > 0.02) return fail('metadata');
        state = 1;
        try {
            // A deferred decoder may already be playing. Stop the clock
            // before drawImage and the four synchronous Canvas readbacks.
            if (sampleWindow) {
                if (kick) v.pause();
                if (!heldFirstFrame()) return fail('metadata');
                if (frameFirst) playing = false;
                holding = true;
            }
            if (!check(0)) return fail('first');
            if (sampleWindow && !heldFirstFrame()) return fail('metadata');
            previous = firstTime;
            state = 2;
            if (sampleWindow) return;
            if (kick) v.playbackRate = 1;
            else v.play().catch(() => fail('play'));
        } catch (_) { fail('canvas'); }
    }
    v.onloadeddata = () => { data = true; if (!playFirst && !frameFirst) first(); };
    v.onplaying = () => {
        if (!frameFirst && kick && v.readyState >= 2) first();
        if (!holding) playing = true;
    };
    v.ontimeupdate = () => {
        if (!playing || (state !== 2 && state !== 3)) return;
        const t = v.currentTime;
        if (!Number.isFinite(t) || t < previous || t > 4.02 || v.seeking) return fail('time');
        previous = t;
        if (t >= firstTime + 0.25) state = 3;
    };
    v.onended = () => {
        if (state !== 3 || !v.ended || !Number.isFinite(v.currentTime) ||
            Math.abs(v.currentTime - 4) > 0.02 || v.currentTime < previous) return fail('end');
        try {
            if (opus && (v.muted || v.volume !== 1 || !Number.isSafeInteger(v.webkitAudioDecodedByteCount)
                    || v.webkitAudioDecodedByteCount <= 0)) return fail('audio');
            if (!check(1)) return fail('last');
            state = 5;
        } catch (_) { fail('canvas'); }
    };
    if (!v.canPlayType(opus ? 'video/webm; codecs="vp9, opus"' : 'video/webm; codecs="vp9"')) return fail('unsupported');
    document.body.appendChild(v);
    if (encoded === null) {
        v.src = '/fixture.webm';
    } else {
        const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
        v.src = URL.createObjectURL(new Blob([bytes], {type:'video/webm'}));
    }
    if (debug) {
        v.load();
        const startSlowly = () => {
            kick = true;
            try {
                v.playbackRate = 0.125;
                v.play().catch(error => {
                    if (!holding || !error || error.name !== 'AbortError') fail('play');
                });
            } catch (_) { fail('play'); }
        };
        if (frameFirst) {
            if (typeof v.requestVideoFrameCallback !== 'function') return fail('callback');
            try {
                v.requestVideoFrameCallback((_, frame) => {
                    if (!frame || !Number.isFinite(frame.mediaTime) ||
                        frame.mediaTime < 0 || frame.mediaTime >= 0.5) return fail('callback');
                    first();
                });
            } catch (_) { return fail('callback'); }
            startSlowly();
        } else if (playFirst) {
            // Wait for playing rather than sampling the pre-playback poster.
            startSlowly();
        } else {
            setTimeout(() => {
                if (state !== 0) return;
                if (v.readyState >= 2) return first();
                startSlowly();
            }, 15000);
        }
    }
})
