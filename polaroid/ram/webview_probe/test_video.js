// Feed synthetic media events to the same callback code embedded in the APK.
const assert = require('node:assert/strict');
const script = require('node:fs').readFileSync(__dirname + '/video.js', 'utf8');
const colors = [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 0]];

function run(mode) {
    const window = {};
    let tileShift = 0;
    const context = {
        clearRect() {},
        drawImage(source) {
            assert.equal(source, video);
            if (mode === 'tainted') throw Error();
        },
        getImageData(x, y) {
            assert([40, 120].includes(x) && [24, 72].includes(y));
            const tile = (x === 120 ? 1 : 0) + (y === 72 ? 2 : 0);
            const rgb = colors[(tile + tileShift) % 4].slice();
            if (mode === 'wrong' && tile === 3) rgb[1] -= 15;
            return {data: [...rgb, mode === 'alpha' ? 254 : 255]};
        },
    };
    const video = {
        videoWidth: 160, videoHeight: 96, readyState: 2, paused: true, ended: false,
        currentTime: 0, duration: mode === 'duration' ? Infinity : 4,
        canPlayType: type => type.includes('vp9') && mode !== 'unsupported' ? 'probably' : '',
        play() {
            this.paused = false;
            return {catch: handler => { if (mode === 'blocked') handler(); }};
        },
    };
    const document = {
        createElement: name => name === 'video' ? video : {getContext: () => context},
        body: {appendChild: elem => assert.equal(elem, video)},
    };
    const URL = {createObjectURL: blob => {
        assert.equal(blob.type, 'video/webm');
        return 'blob:test';
    }};
    const init = new Function('document', 'window', 'URL', script + "('AA==')");
    init(document, window, URL);
    if (mode === 'unsupported') return window.midVideo();
    assert.equal(video.src, 'blob:test');
    video.onloadeddata();
    if (mode === 'ok') assert.equal(window.midVideo(), 2);
    if (mode !== 'noPlaying') video.onplaying();
    if (mode === 'seek') video.onseeking();
    if (mode === 'error') video.onerror();
    if (mode !== 'noTime') {
        video.currentTime = mode === 'slow' ? 4 : 1;
        video.ontimeupdate();
        if (mode === 'ok') assert.equal(window.midVideo(), 3);
    }
    if (mode === 'rewind') {
        video.currentTime = 0.1;
        video.ontimeupdate();
    }
    tileShift = mode === 'stale' ? 0 : 1;
    video.currentTime = mode === 'early' ? 2 : 4;
    video.ended = true;
    if (mode !== 'noEnd') video.onended();
    return window.midVideo();
}

for (const [mode, verdict] of Object.entries({
    ok: 5, slow: 5, tainted: 'canvas', wrong: 'first', alpha: 'first',
    unsupported: 'unsupported', duration: 'metadata', blocked: 'play',
    noTime: 'end', noPlaying: 'end', seek: 'seek', error: 'media', rewind: 'time',
    stale: 'last', early: 'end', noEnd: 3,
})) assert.equal(run(mode), verdict, mode);
