// Only called by the VIDEO action with an in-package VP9 fixture.
(encoded => {
    const v = document.createElement('video');
    const canvas = document.createElement('canvas');
    canvas.width = v.width = 160;
    canvas.height = v.height = 96;
    const ctx = canvas.getContext('2d', {willReadFrequently: true});
    const colors = [[255,0,0], [0,255,0], [0,0,255], [255,255,0]];
    let state = 0, playing = false, previous = 0;
    window.midVideo = () => state;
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
    v.muted = true;
    v.playsInline = true;
    v.preload = 'auto';
    v.onerror = () => fail('media');
    v.onseeking = () => fail('seek');
    v.onloadeddata = () => {
        if (state !== 0 || !v.paused || v.currentTime !== 0 ||
            !Number.isFinite(v.duration) || Math.abs(v.duration - 4) > 0.02) return fail('metadata');
        state = 1;
        try {
            if (!check(0)) return fail('first');
            state = 2;
            v.play().catch(() => fail('play'));
        } catch (_) { fail('canvas'); }
    };
    v.onplaying = () => { playing = true; };
    v.ontimeupdate = () => {
        if (!playing || (state !== 2 && state !== 3)) return;
        const t = v.currentTime;
        if (!Number.isFinite(t) || t < previous || t > 4.02 || v.seeking) return fail('time');
        previous = t;
        if (t >= 0.25) state = 3;
    };
    v.onended = () => {
        if (state !== 3 || !v.ended || !Number.isFinite(v.currentTime) ||
            Math.abs(v.currentTime - 4) > 0.02 || v.currentTime < previous) return fail('end');
        try {
            if (!check(1)) return fail('last');
            state = 5;
        } catch (_) { fail('canvas'); }
    };
    if (!v.canPlayType('video/webm; codecs="vp9"')) return fail('unsupported');
    document.body.appendChild(v);
    const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
    v.src = URL.createObjectURL(new Blob([bytes], {type:'video/webm'}));
})
