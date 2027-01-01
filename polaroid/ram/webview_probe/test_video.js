// Feed synthetic media events to the same callback code embedded in the APK.
const assert = require('node:assert/strict');
const script = require('node:fs').readFileSync(__dirname + '/video.js', 'utf8');
const colors = [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 0]];

function run(mode, debug = false, sampleWindow = false, control = false, bounds = {}, playFirst = false, frameFirst = false, http = false, opus = false) {
    let timer, loads = 0, plays = 0;
    const window = {innerWidth: 1024, innerHeight: 600};
    const viewport = {left: 0, top: 0, width: window.innerWidth, height: window.innerHeight};
    let visible;
    const hits = [];
    let tileShift = 0, draws = 0;
    const context = {
        clearRect() {},
        drawImage(source) {
            assert.equal(source, video);
            draws++;
            // A slow synchronous readback can outlast the first media frame.
            if (mode === 'kickSlowDraw' && draws === 1 && !source.paused) {
                source.currentTime = 2.1;
                tileShift = 1;
            }
            if (mode === 'kickAdvanceDuringRead') source.currentTime = 0.5;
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
    const canvas = {
        style: {},
        getContext: () => context,
        getBoundingClientRect: () => ({...viewport, ...bounds.canvas}),
    };
    let callback;
    const video = {
        requestVideoFrameCallback: mode === "missing" ? undefined : cb => {
            assert.equal(plays, 0);
            if (mode === "throws") throw new Error();
            callback = cb;
        },
        videoWidth: 160, videoHeight: 96, readyState: 2, paused: true, ended: false,
        style: {},
        getBoundingClientRect: () => ({...viewport, ...bounds.video}),
        replaceWith(elem) {
            assert.equal(visible, video);
            assert.equal(elem, canvas);
            assert.equal(elem.style.cssText, this.style.cssText);
            visible = elem;
        },
        pause() {
            if (mode === 'kickPauseLate') this.currentTime = 0.5;
            if (mode !== 'kickNoPause') this.paused = true;
        },
        networkState: 2,
        load() { loads++; },
        currentTime: 0, duration: mode === 'duration' ? Infinity : 4,
        canPlayType: type => type.includes('vp9') && mode !== 'unsupported' ? 'probably' : '',
        play() {
            plays++;
            this.paused = false;
            return {catch: handler => { if (mode === 'blocked') handler(); }};
        },
    };
    const document = {
        createElement: name => name === 'video' ? video : canvas,
        body: {appendChild(elem) { assert.equal(elem, video); visible = elem; }},
        elementFromPoint(x, y) {
            assert(Math.abs(x - window.innerWidth / 2) <= 1);
            assert(Math.abs(y - window.innerHeight / 2) <= 1);
            const name = visible === video ? 'video' : 'canvas';
            hits.push(name);
            return name === bounds.covered ? null : visible;
        },
    };
    const URL = {createObjectURL: blob => {
        assert.equal(blob.type, 'video/webm');
        return 'blob:test';
    }};
    const init = new Function('document', 'window', 'URL', 'setTimeout',
                              script + "(" + (http ? "null" : "'AA=='") + "," + debug + "," + sampleWindow + "," + control + "," + playFirst + "," + frameFirst + "," + opus + ")");
    init(document, window, URL, (cb, ms) => {
        assert.equal(ms, 15000);
        timer = cb;
    });
    if (sampleWindow && control) {
        assert.equal(window.midControl(), 'STATE');
        assert.equal(visible, video);
    } else assert.equal(window.midControl, undefined);
    if (mode === 'unsupported') return window.midVideo();
    assert.equal(video.muted, !opus);
    assert.equal(video.src, http ? '/fixture.webm' : 'blob:test');
    assert.equal(loads, debug ? 1 : 0);
    if (sampleWindow) {
        assert.match(video.style.cssText, /object-fit:fill/);
        assert.equal(window.midResume(), false);
    }
    if (debug) {
        video.onloadedmetadata();
        if (!playFirst && !frameFirst) assert.equal(window.midTrace(), 12210000);
    }
    if (frameFirst) {
        if (mode === 'missing' || mode === 'throws') return window.midVideo();
        assert.equal(plays, 1);
        assert.equal(video.playbackRate, 0.125);
        video.onloadeddata();
        if (mode !== 'beforePlaying') video.onplaying();
        assert.equal(draws, 0);
        assert.equal(window.midVideo(), 0);
        if (mode === 'pending') return window.midVideo();
        video.currentTime = mode === 'kickLate' ? 0.5 : 0.1;
        const times = {late: 0.5, negative: -1, invalid: NaN};
        callback(0, mode === 'empty' ? null : {mediaTime: times[mode] ?? 0});
        if (mode === 'beforePlaying') video.onplaying();
    } else if (playFirst) {
        assert.equal(timer, undefined);
        assert.equal(plays, 1);
        assert.equal(video.playbackRate, 0.125);
        if (mode === 'blocked') return window.midVideo();
        video.onloadeddata();
        assert.equal(window.midVideo(), 0);
        assert.equal(draws, 0);
        if (mode === 'noPlaying') return window.midVideo();
        video.currentTime = mode === 'kickLate' ? 0.5 : 0.1;
        video.onplaying();
        video.onloadeddata();
    } else if (mode.startsWith('kick')) {
        video.readyState = 1;
        timer();
        assert.equal(plays, 1);
        assert.equal(video.playbackRate, 0.125);
        assert.equal(window.midTrace(), 11210100);
        video.currentTime = mode === 'kickLate' ? 0.5 : 0.1;
        video.readyState = 2;
        if (mode === 'kickWrong') tileShift = 1;
        if (mode === 'kickNoData') video.onplaying();
        else video.onloadeddata();
        if (!sampleWindow && (mode === 'kick' || mode === 'kickNoData')) assert.equal(video.playbackRate, 1);
    } else if (mode === 'ready') {
        timer();
    } else {
        video.onloadeddata();
        if (debug) timer();
    }
    assert(plays <= 1);
    if (sampleWindow && window.midVideo() === 2) {
        assert.equal(video.paused, true);
        assert.equal(plays, playFirst || frameFirst || mode.startsWith('kick') ? 1 : 0);
        if (mode === 'kickRewind') video.currentTime = 0;
        if (mode === 'invalidTime') video.currentTime = NaN;
        if (mode === 'seeking') video.seeking = true;
        if (control) {
            if (mode === 'lateControl') video.currentTime = 0.5;
            if (mode === 'unpaused') video.paused = false;
            const result = window.midControl();
            assert.equal(draws, 1);
            if (result === 'READY' || result === 'CANVAS_BOUNDS') {
                assert.equal(visible, canvas);
                assert.equal(window.midControl(), 'STATE');
                assert.equal(window.midResume(), false);
            } else assert.equal(visible, video);
            if (result === 'READY') assert.deepEqual(hits, ['video', 'canvas']);
            assert.equal(plays, playFirst || frameFirst || mode.startsWith('kick') ? 1 : 0);
            return result;
        }
        if (['lateResume', 'kickRewind', 'invalidTime', 'seeking'].includes(mode)) {
            if (mode === 'lateResume') video.currentTime = 0.5;
            return window.midResume();
        }
        assert.equal(window.midResume(), true);
        assert.equal(video.playbackRate, 1);
        assert.equal(window.midResume(), false);
    }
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
    if (opus) {
        if (mode !== 'missingCount') video.webkitAudioDecodedByteCount = mode === 'empty' ? 0 : 28000;
        if (mode === 'muted') video.muted = true;
        if (mode === 'zeroVolume') video.volume = 0;
        if (mode === 'briefMute') {
            video.muted = true;
            video.onvolumechange();
            video.muted = false;
        }
    }
    video.ended = true;
    if (mode !== 'noEnd') video.onended();
    return window.midVideo();
}

for (const [mode, verdict] of Object.entries({
    ok: 5, slow: 5, tainted: 'canvas', wrong: 'first', alpha: 'first',
    unsupported: 'unsupported', duration: 'metadata', blocked: 'play',
    noTime: 'end', noPlaying: 'end', seek: 'seek', error: 'media', rewind: 'time',
    stale: 'last', early: 'end', noEnd: 3,
})) {
    assert.equal(run(mode), verdict, mode);
    assert.equal(run(mode, true), verdict, mode);
}
for (const [mode, verdict] of Object.entries({
    kick: 5, kickLate: 'metadata', kickWrong: 'first', kickNoData: 5, ready: 5,
})) assert.equal(run(mode, true), verdict, mode);

for (const mode of ['ok', 'kick', 'kickNoData', 'kickSlowDraw', 'ready']) {
    assert.equal(run(mode, true, true), 5, mode);
}
for (const mode of ['kickLate', 'kickPauseLate', 'kickNoPause', 'kickAdvanceDuringRead']) {
    assert.equal(run(mode, true, true), 'metadata', mode);
}
assert.equal(run('kickWrong', true, true), 'first');
for (const mode of ['lateResume', 'kickRewind', 'invalidTime', 'seeking']) {
    assert.equal(run(mode, true, true), false, mode);
}
assert.equal(run('stale', true, true), 'last');
assert.equal(run('blocked', true, true), 'play');

assert.equal(run('ok', true, false, true), 5);
for (const mode of ['ok', 'kick', 'kickNoData', 'kickSlowDraw', 'ready']) {
    assert.equal(run(mode, true, true, true), 'READY', mode);
}
for (const mode of ['lateControl', 'unpaused', 'kickRewind', 'invalidTime', 'seeking']) {
    assert.equal(run(mode, true, true, true), 'STATE', mode);
}
for (const element of ['video', 'canvas']) {
    const expected = element.toUpperCase() + '_BOUNDS';
    assert.equal(run('ok', true, true, true, {covered: element}), expected);
    for (const [field, value] of Object.entries({left: 0, top: 0, width: 1024, height: 600})) {
        for (const delta of [-2, -1, 1, 2]) {
            const result = run('ok', true, true, true, {[element]: {[field]: value + delta}});
            assert.equal(result, Math.abs(delta) === 1 ? 'READY' : expected, element + '.' + field);
        }
    }
}

for (const [mode, verdict] of Object.entries({
    ok: 5, noPlaying: 0, blocked: 'play', kickSlowDraw: 5, stale: 'last',
    kickLate: 'metadata', kickNoPause: 'metadata', kickAdvanceDuringRead: 'metadata',
})) assert.equal(run(mode, true, true, false, {}, true), verdict, mode);

for (const [mode, verdict] of Object.entries({
    ok: 5, beforePlaying: 5, pending: 0, missing: 'callback', throws: 'callback',
    late: 'callback', negative: 'callback', invalid: 'callback', empty: 'callback',
    kickLate: 'metadata', kickNoPause: 'metadata', stale: 'last', wrong: 'first',
})) assert.equal(run(mode, true, true, false, {}, false, true), verdict, mode);

assert.equal(run('ok', true, true, false, {}, false, false, true), 5);
assert.equal(run('blocked', true, true, false, {}, false, false, true), 'play');

for (const mode of ['ok', 'missingCount', 'empty', 'muted', 'zeroVolume', 'briefMute']) {
    assert.equal(run(mode, true, true, false, {}, false, false, true, true),
                 mode === 'ok' ? 5 : 'audio', mode);
}

// The peer page must not report the first sample on loadeddata alone.
for (const [mode, verdict] of Object.entries({
    ok: 5, noPlaying: 0, blocked: 'play', missingCount: 'audio', muted: 'audio',
    kickLate: 'metadata', kickNoPause: 'metadata', stale: 'last',
})) assert.equal(run(mode, true, true, false, {}, true, false, true, true), verdict, mode);
