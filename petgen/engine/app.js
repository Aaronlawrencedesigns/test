// Chunky: realistic footage edition.
//
// Sitting & watching: blends the 4 nearest images of a 5x3 grid of head
// directions (assets/gaze/{col}_{row}.webp) so his head follows the cursor.
// Everything else plays transparent video clips (assets/clips/*.webm) that
// start and end on shared keyframes, so they chain seamlessly.
(() => {
  const api = window.dogApi;
  const $ = (id) => document.getElementById(id);
  const canvas = $('dog');
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  const gazeCanvas = document.createElement('canvas');
  const gctx = gazeCanvas.getContext('2d');
  // What the head-tracking showed when the last head change began; each new
  // change fades from exactly this, so fast mouse moves never pop.
  const gazeFrom = document.createElement('canvas');
  const gfctx = gazeFrom.getContext('2d');
  const GAZE_FADE_MS = 160;
  // Snapshot of the last frame shown before a cut; faded out over the new
  // picture so clip boundaries never pop even if the AI frames differ slightly.
  const fadeCanvas = document.createElement('canvas');
  const fctx = fadeCanvas.getContext('2d');
  const FADE_MS = 280;
  let fadeStart = -1e9;
  let dogLayer = null; // what was drawn last frame (for snapshots)

  // Where his head and the ground are inside the 640x640 asset frame (0..1)
  // A generated pet (petgen) ships its own measurements in window.PET; Chunky's are the defaults.
  const PET = window.PET || {};
  const NAME = PET.name || 'Chunky';
  const HEAD = PET.head || { x: 0.5, y: 0.44 };
  const GROUND_Y = 0.96;
  // Chunky lives in the square at the BOTTOM of the window. The window can be
  // taller than that (it grows upward while the food tray is open).
  const SZ = () => window.innerWidth;
  const stageTop = () => Math.max(0, window.innerHeight - window.innerWidth);
  const EAR_TOP = PET.earTop || 0.30;   // top of his ears when sitting, in the square (0..1)
  const TRAY_LIFT = 0.25; // gap between his ears and the food tray (x his width; 100px at Normal)
  const SHADOW_W = { sit: 0.19, lie: 0.36, sleep: 0.36 };

  // Clip graph: every clip goes from one resting state to another.
  const CLIPS = {
    wag:         { from: 'sit', to: 'sit', say: '♥' },
    bark:        { from: 'sit', to: 'sit', say: () => pick(PET.species === 'cat' ? ['Meow!', 'Mrrp!', 'Mew!'] : ['Woof!', 'Arf!', 'Boof!']) },
    puppy:       { from: 'sit', to: 'sit', say: '🥺' },
    poop:        { from: 'sit', to: 'sit', say: '💩 …oops', sayAt: 0.6 },
    lie_down:    { from: 'sit', to: 'lie' },
    get_up:      { from: 'lie', to: 'sit' },
    fall_asleep: { from: 'lie', to: 'sleep' },
    sleep_loop:  { from: 'sleep', to: 'sleep', loop: true },
    wake_up:     { from: 'sleep', to: 'sit', say: '!', sayAt: 0.3 },
    stand:       { from: 'sit', to: 'sit' },   // stands up on his hind legs
    eat:         { from: 'sit', to: 'sit' },   // chews, swallows, licks his lips
  };
  // How to get from one resting state to another
  const ROUTES = { 'lie>sit': 'get_up', 'sit>lie': 'lie_down', 'lie>sleep': 'fall_asleep', 'sleep>sit': 'wake_up' };

  // Where the footage lives (the web version sets window.CHUNKY_ASSETS).
  const ASSETS = window.CHUNKY_ASSETS || '../assets/';
  const pick = (a) => a[Math.floor(Math.random() * a.length)];
  const rand = (a, b) => a + Math.random() * (b - a);
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  // ------------------------------------------------------------ assets
  const loadImg = (src) => new Promise((res) => {
    const im = new Image();
    im.onload = () => res(im);
    im.onerror = () => res(null);
    im.src = src;
  });
  const gaze = [];
  // Head-tracking frames (tools/build_look_frames.py): real video frames only,
  // rows = head heights top->bottom, cols = far left -> far right. Exactly one
  // is shown at a time, so there is never a blended/ghosted in-between.
  // Regenerating them? Update this from assets/look/meta.json.
  const LOOK = PET.look || {"rows": 5, "cols": 33, "x": 162, "y": 191, "w": 317, "h": 425, "frame": 640};
  const look = Array.from({ length: LOOK.rows }, () => []);
  // fractional row index for a head height v (0 up .. 2 down) when rows sit at uneven heights vs (ascending)
  function rowAt(vs, v) {
    if (v <= vs[0]) return 0;
    for (let r = 1; r < vs.length; r++) if (v <= vs[r]) return r - 1 + (v - vs[r - 1]) / (vs[r] - vs[r - 1]);
    return vs.length - 1;
  }
  const stills = {};
  const videos = {};
  // Safari (iPhone, iPad, Mac) can't play VP9 WebM with alpha: there each clip is a "stacked alpha" MP4 (colour on
  // top flattened onto grey, alpha as grey underneath; petgen/media.webm_to_stacked_mp4) put back together on a
  // canvas. Chrome, Firefox and the Mac app (Electron = Chromium) keep the WebM. window.CHUNKY_STACKED overrides.
  const UA = navigator.userAgent || '';
  const STACKED = typeof window.CHUNKY_STACKED === 'boolean' ? window.CHUNKY_STACKED
    : /iPad|iPhone|iPod/.test(UA) || (/Macintosh/.test(UA) && navigator.maxTouchPoints > 1)
      || (/Safari\//.test(UA) && !/Chrome|Chromium|CriOS|FxiOS|Edg|OPR|Electron|Android/.test(UA));
  function unstack(v) {
    // compose the current frame of a stacked MP4 into a transparent canvas (once per new frame)
    const w = v.videoWidth, h = v.videoHeight >> 1;
    if (!w || !h) return null;
    const st = v._st || (v._st = { src: document.createElement('canvas'), out: document.createElement('canvas'), t: -1 });
    if (st.out.width !== w || st.out.height !== h) {
      st.src.width = w; st.src.height = h * 2; st.out.width = w; st.out.height = h;
      st.sctx = st.src.getContext('2d', { willReadFrequently: true });
      st.octx = st.out.getContext('2d');
      st.img = st.octx.createImageData(w, h);
      st.t = -1;
    }
    if (st.t === v.currentTime) return st.out;
    st.t = v.currentTime;
    st.sctx.drawImage(v, 0, 0);
    const px = st.sctx.getImageData(0, 0, w, h * 2).data, o = st.img.data, n = w * h * 4;
    for (let i = 0; i < n; i += 4) {
      const a = px[n + i];                       // alpha from the lower half (grey: R = G = B)
      if (a < 8) { o[i + 3] = 0; continue; }
      o[i + 3] = a;
      if (a > 247) { o[i] = px[i]; o[i + 1] = px[i + 1]; o[i + 2] = px[i + 2]; continue; }
      const k = 255 / a, g = 128 * (255 - a) / 255;          // undo the flattening onto grey at soft edges
      o[i] = Math.min(255, Math.max(0, (px[i] - g) * k));
      o[i + 1] = Math.min(255, Math.max(0, (px[i + 1] - g) * k));
      o[i + 2] = Math.min(255, Math.max(0, (px[i + 2] - g) * k));
    }
    st.octx.putImageData(st.img, 0, 0);
    return st.out;
  }
  const clipLayer = (v) => (v._stacked ? unstack(v) : v);

  async function loadAssets() {
    const jobs = [];
    for (let r = 0; r < 3; r++) {
      gaze[r] = [];
      for (let c = 0; c < 5; c++) jobs.push(loadImg(`${ASSETS}gaze/${c}_${r}.webp`).then((im) => (gaze[r][c] = im)));
    }
    for (const n of ['sit', 'lie', 'sleep']) jobs.push(loadImg(`${ASSETS}stills/${n}.webp`).then((im) => (stills[n] = im)));
    // tracking frames load in the background; the 5x3 grid is used until they're ready
    const lj = [];
    for (let r = 0; r < LOOK.rows; r++) for (let i = 0; i < LOOK.cols; i++) lj.push(loadImg(`${ASSETS}look/${r}_${i}.webp`).then((im) => (look[r][i] = im)));
    Promise.all(lj).then(() => { S.sweepReady = look.every((row) => row.length === LOOK.cols && row.every(Boolean)); });
    await Promise.all(jobs);
    for (const name of Object.keys(CLIPS)) {
      const v = document.createElement('video');
      v.src = `${ASSETS}clips/${name}.${STACKED ? 'mp4' : 'webm'}`;
      v._stacked = STACKED;
      v.muted = true;
      v.playsInline = true;
      v.preload = 'auto';
      v.loop = !!CLIPS[name].loop;
      v.addEventListener('error', () => {
        // no Safari copy (e.g. a pet made before they existed): fall back to the WebM once
        if (v._stacked) { v._stacked = false; v.src = `${ASSETS}clips/${name}.webm`; v.load(); return; }
        CLIPS[name].missing = true;
      });
      videos[name] = v;
    }
  }

  // ------------------------------------------------------------- state
  const S = {
    rest: 'sit',          // resting state: sit | lie | sleep
    clip: null,           // name of clip playing
    busy: false,
    cursor: { x: -1e4, y: -1e4 },
    lastMoveAt: performance.now(),
    over: false,
    dragging: false,
    dragMoved: 0,
    u: 2, v: 1,           // current gaze grid position (smoothed)
    gc: 2, gr: 1,         // grid cell shown
    cellAt: 0,
    centerGaze: false,
  };

  // ------------------------------------------------------------ bubble
  const bubble = $('bubble');
  let bubbleTimer;
  function say(text, ms = 1300) {
    if (!text) return;
    bubble.textContent = typeof text === 'function' ? text() : text;
    bubble.classList.add('show');
    clearTimeout(bubbleTimer);
    bubbleTimer = setTimeout(() => bubble.classList.remove('show'), ms);
  }
  const zzz = $('zzz');

  // ------------------------------------------------------------- clips
  function playClip(name) {
    const meta = CLIPS[name];
    const v = videos[name];
    if (!v || meta.missing) return Promise.resolve(false);
    return new Promise(async (resolve) => {
      // Let his head swing back to centre first so the cut into the clip is invisible.
      if (S.rest === 'sit' && !S.clip) {
        S.centerGaze = true;
        const t0 = performance.now();
        while ((Math.abs(S.u - 2) > 0.06 || Math.abs(S.v - 1) > 0.06 || performance.now() - S.cellAt < GAZE_FADE_MS + 20) && performance.now() - t0 < 700) await wait(16);
      }
      v.currentTime = 0;
      try { await v.play(); } catch (err) { console.warn('clip failed', name, err); S.centerGaze = false; return resolve(false); }
      snapshot();
      S.clip = name;
      S.centerGaze = false;
      if (meta.say) setTimeout(() => say(meta.say), (meta.sayAt || 0.15) * v.duration * 1000);
      if (meta.loop) return resolve(true);
      v.onended = () => {
        v.onended = null;
        snapshot();
        S.rest = meta.to;
        S.clip = null;
        resolve(true);
      };
    });
  }

  function snapshot() {
    fctx.clearRect(0, 0, fadeCanvas.width, fadeCanvas.height);
    if (dogLayer) fctx.drawImage(dogLayer, 0, 0, fadeCanvas.width, fadeCanvas.height);
    fadeStart = performance.now();
  }

  function stopLoop() {
    if (S.clip && CLIPS[S.clip].loop) {
      snapshot();
      videos[S.clip].pause();
      S.clip = null;
    }
  }

  async function goTo(state) {
    stopLoop();
    let guard = 0;
    while (S.rest !== state && guard++ < 4) {
      let route = ROUTES[`${S.rest}>${state}`];
      if (!route) route = S.rest === 'sleep' ? 'wake_up' : S.rest === 'lie' ? 'get_up' : 'lie_down';
      if (!(await playClip(route))) S.rest = CLIPS[route].to; // missing clip: just jump
    }
    if (S.rest === 'sleep') { zzz.classList.add('show'); playClip('sleep_loop'); } else zzz.classList.remove('show');
  }

  async function act(name, fromUser = true) {
    if (S.busy) {
      if (fromUser) S.pending = name; // remember the latest request, run it next
      return;
    }
    S.busy = true;
    try {
      if (fromUser) S.lastMoveAt = performance.now();   // only YOUR activity resets the nap timer
      if (name === 'sit' || name === 'lie' || name === 'sleep') await goTo(name);
      else if (name.startsWith('eat:')) {
        await goTo('sit');
        await eat(name.slice(4));
      } else {
        await goTo(CLIPS[name].from);
        await playClip(name);
      }
    } finally {
      S.busy = false;
    }
    if (S.pending) {
      const next = S.pending;
      S.pending = null;
      act(next);
    }
  }

  // --------------------------------------------------------- autonomy
  // No mouse movement for NAP_AFTER_MS: he lies down and falls asleep, and stays
  // asleep until the mouse moves again. His little tricks only happen while
  // you're around (mouse moved recently). Playful mode (on by default; menu checkbox, sent as the
  // action 'playful:on' / 'playful:off'): a random trick about every 2 minutes while you use the mouse.
  const NAP_AFTER_MS = 30000;
  const TRICK_EVERY = [105000, 135000];   // ~2 min (was 20-45 s: too busy)
  let nextIdleAt = performance.now() + rand(...TRICK_EVERY);
  function autonomy(now) {
    if (S.busy || S.dragging || S.noAuto || S.food) return;
    const idle = now - S.lastMoveAt;
    if (idle > NAP_AFTER_MS) {
      if (S.rest !== 'sleep') { S.napping = true; act('sleep', false); }
      return;
    }
    // Lying down: head tracking only works sitting, so while the mouse is being used he gets back up.
    // Lay down on his own: after a 5-10 s rest. Chosen "Lie down" from the menu: respected for 20 s.
    // However he ended up lying (e.g. a nap interrupted half-way), a missing timer is started here,
    // so he never stays down for good while you move the mouse.
    if (S.rest === 'lie') {
      if (!S.lieUntil) S.lieUntil = now + (S.userLie ? 20000 : rand(5000, 10000));
      if (now > S.lieUntil && idle < 3000) {
        S.lieUntil = 0;
        S.userLie = false;
        act('sit', false);
        return;
      }
    }
    if (S.rest === 'sleep' || S.playfulOff || now < nextIdleAt) return;
    nextIdleAt = now + rand(...TRICK_EVERY);
    if (S.rest === 'lie') return;   // (getting up is handled above)
    // (no barking on his own: bark only plays when chosen from the menu)
    const r = Math.random();
    // (no poop: removed from the product Nov 20; older pets still have the clip but it isn't offered)
    if (r < 0.35) act('wag', false);
    else if (r < 0.55) act('puppy', false);
    else if (r < 0.7) act('stand', false);
    else if (PET.noLie) act('wag', false);   // (pets without Lie down: they only lie down on the way to sleep)
    else act('lie', false).then(() => { S.lieUntil = performance.now() + rand(5000, 10000); });
  }

  // ------------------------------------------------------------ input
  api.onCursor(({ cursor, bounds }) => {
    const now = performance.now();
    const prev = S.screenCursor;
    const moved = !prev || prev.x !== cursor.x || prev.y !== cursor.y;
    if (S.dragging && prev && moved) {
      const dx = cursor.x - prev.x, dy = cursor.y - prev.y;
      S.dragMoved += Math.abs(dx) + Math.abs(dy);
      if (S.dragMoved > 4) api.drag(dx, dy);
    }
    S.screenCursor = cursor;
    if (moved) {
      S.lastMoveAt = now;
      // Mouse moved: wake him from a nap (even if he's still settling down; the
      // wake-up is queued). If you chose Sleep yourself, he stays asleep until
      // you pick something else.
      if ((S.rest === 'sleep' || S.napping) && !S.dragging && !S.stayAsleep) {
        S.napping = false;
        act('sit');
      }
    }
    const sx = bounds.width / window.innerWidth;
    const sy = bounds.height / window.innerHeight;
    S.cursor.x = (cursor.x - bounds.x) / sx;
    S.cursor.y = (cursor.y - bounds.y) / sy;

    // Click-through everywhere except on Chunky's pixels.
    let over = false;
    const { x, y } = S.cursor;
    const yc = y - stageTop();   // y inside his square
    if (x >= 0 && yc >= 0 && x < SZ() && yc < SZ()) {
      const d = window.devicePixelRatio || 1;
      over = ctx.getImageData(Math.floor(x * d), Math.floor(yc * d), 1, 1).data[3] > 40;
    }
    const overTray = trayOpen() && inRect(tray.getBoundingClientRect(), x, y, 6);
    const overMenu = menuBtn && menuBtn.classList.contains('show') && inRect(menuBtn.getBoundingClientRect(), x, y, 6);
    S.overDog = over;
    if (menuBtn) showMenuBtn((over || overMenu) && !S.food && !S.dragging);
    if (overTray || overMenu || S.food) over = true;   // the tray, the menu button and a held food stay clickable
    if (over !== S.over) {
      S.over = over;
      api.setHover(over || S.dragging);
    }
  });

  // "Menu" pill above the pet while the pointer is on it (the desktop app turns it on with
  // dogApi.menuButton): one click opens the same menu as the menu-bar icon / right-click.
  const menuBtn = api.menuButton ? document.createElement('button') : null;
  // top-centre of the pet (window coordinates): the desktop app opens its menu just above it
  const petTop = () => ({ x: Math.round(SZ() / 2), y: Math.round(stageTop() + EAR_TOP * SZ()) });
  function placeMenuBtn() {
    if (!menuBtn) return;
    const W = SZ();
    menuBtn.style.left = `${W / 2}px`;
    // centred on the pet, a little below the middle of its body (ears ~EAR_TOP, paws ~0.96)
    menuBtn.style.top = `${stageTop() + (EAR_TOP + (0.96 - EAR_TOP) * 0.58) * W}px`;
  }
  function showMenuBtn(on) {
    if (on) { placeMenuBtn(); menuBtn.classList.add('show'); }
    else menuBtn.classList.remove('show');            // gone as soon as the pointer leaves
  }
  if (menuBtn) {
    menuBtn.id = 'menu-btn';
    menuBtn.type = 'button';
    menuBtn.textContent = 'Menu';
    menuBtn.setAttribute('aria-label', `Menu for ${NAME}`);
    document.body.appendChild(menuBtn);
    menuBtn.addEventListener('mousedown', (e) => { e.stopPropagation(); e.preventDefault(); api.contextMenu(petTop()); });
    addEventListener('resize', placeMenuBtn);
  }

  window.addEventListener('mousedown', (e) => {
    if (e.button !== 0 || !S.over || S.food || (e.target.closest && e.target.closest('#tray, #menu-btn'))) return;
    S.dragging = true;
    S.dragMoved = 0;
    api.setHover(true);
  });
  window.addEventListener('mouseup', (e) => {
    if (e.button !== 0 || !S.dragging) return;
    S.dragging = false;
    api.setHover(S.over);
    if (S.dragMoved > 4) return say('Wheee!', 900);
    S.lastMoveAt = performance.now();
    if (S.stayAsleep) return say('zzz…', 1100);
    if (S.rest === 'sleep' || S.rest === 'lie') act('sit');
    else act(pick(['wag', 'puppy', 'stand']));
  });
  window.addEventListener('contextmenu', (e) => { e.preventDefault(); api.contextMenu(petTop()); });
  api.onAction((name) => {
    if (name === 'playful:on' || name === 'playful:off') {   // a setting, not an action
      S.playfulOff = name === 'playful:off';
      nextIdleAt = performance.now() + rand(...TRICK_EVERY);
      return;
    }
    S.napping = false;
    if (name === 'feed') return showTray();
    if (name === 'lie' && PET.noLie) name = 'sleep';   // (an older menu: pets without Lie down go to sleep)
    S.stayAsleep = name === 'sleep'; // chosen sleep lasts until another action is chosen
    S.userLie = name === 'lie';       // chosen lie-down: stays down 20 s, then gets up once the mouse moves
    S.lieUntil = 0;
    act(name);
  });


  // ----------------------------------------------------------- feeding
  // A tray of foods (menu: Feed Chunky). Drag one onto him: he eats it in
  // three bites, chews and licks his lips (eat clip), then does a happy wiggle.
  const tray = $('tray');
  const held = $('held');
  const FOODS = ['🍩', '🌭', '🧁', '🍕', '🍔'];
  const CRUMBS = {
    '🍩': ['#8a5a3b', '#f4a7c1', '#f7d774'], '🌭': ['#c97b4a', '#e8b04b', '#c0392b'],
    '🧁': ['#f6e7b0', '#f19cc0', '#7ec8e3'], '🍕': ['#f2c14e', '#c0392b', '#e9a23b'],
    '🍔': ['#c58b52', '#5c3a21', '#7cb342'],
  };
  const MOUTH = PET.mouth || { x: 0.5, y: 0.54 };   // in the 640x640 frame, sitting
  tray.innerHTML = FOODS.map((f) => `<span class="food" data-food="${f}" role="button" aria-label="Drag to feed ${NAME}">${f}</span>`).join('');
  const inRect = (r, x, y, pad = 0) => x >= r.left - pad && x <= r.right + pad && y >= r.top - pad && y <= r.bottom + pad;
  const trayOpen = () => tray.classList.contains('show');
  let trayTimer;
  // Pages can place the tray differently (dogApi.trayLift: gap above the ears x his width;
  // dogApi.trayAlign 'right': at the right edge instead of over his head).
  const LIFT = typeof api.trayLift === 'number' ? api.trayLift : TRAY_LIFT;
  // always from this pet's ear height (the CSS assumes Chunky's 0.30: on pets with lower ears the tray stood higher
  // than fitTray asked room for and its top was cut off, e.g. Peaches, Dec 26)
  tray.style.bottom = `calc(${(1 - EAR_TOP) * 100}vw + 6px + ${LIFT * 100}vw)`;
  if (api.trayAlign === 'right') tray.classList.add('align-right');
  function showTray(on = !trayOpen()) {
    tray.classList.toggle('show', on);
    clearTimeout(trayTimer);
    if (on) keepTray();
    fitTray();
  }
  // The tray stands on top of his head; ask for just enough extra window
  // height above his square to fit it (0 when it's closed).
  let extraAsked = -1;
  function fitTray() {
    const need = trayOpen() ? Math.ceil(tray.offsetHeight + 14 + LIFT * SZ() - EAR_TOP * SZ()) : 0;
    const px = Math.max(0, need);
    if (Math.abs(px - extraAsked) > 1) { extraAsked = px; api.setExtraTop && api.setExtraTop(px); }
  }
  function keepTray() {   // the tray tucks itself away after a quiet minute
    clearTimeout(trayTimer);
    trayTimer = setTimeout(() => { if (!S.food) showTray(false); }, 60000);
  }
  function placeHeld(x, y) { held.style.left = `${x}px`; held.style.top = `${y}px`; }

  tray.addEventListener('mousedown', (e) => {
    const f = e.target.closest('.food');
    if (!f || e.button !== 0) return;
    e.preventDefault();
    S.food = f.dataset.food;
    S.foodFrom = f.getBoundingClientRect();
    held.textContent = S.food;
    held.style.transition = 'none';
    held.style.transform = 'translate(-50%, -50%) scale(1)';
    placeHeld(e.clientX, e.clientY);
    held.classList.add('show');
    f.classList.add('taken');
    S.lastMoveAt = performance.now();
    keepTray();
    api.setHover(true);
  });
  window.addEventListener('mousemove', (e) => { if (S.food && !S.eating) placeHeld(e.clientX, e.clientY); });
  window.addEventListener('mouseup', (e) => {
    if (!S.food || e.button !== 0 || S.eating) return;
    const { x, y } = S.cursor;
    const W = SZ();
    const nearMouth = Math.hypot(x - MOUTH.x * W, y - (stageTop() + MOUTH.y * W)) < 0.2 * W;
    if (S.overDog || nearMouth) {
      S.eating = true;
      S.stayAsleep = false;
      act(`eat:${S.food}`);
    } else {
      // missed him: the food floats back to the tray
      const r = S.foodFrom, food = S.food;
      held.style.transition = 'left .35s ease, top .35s ease, transform .35s ease';
      placeHeld(r.left + r.width / 2, r.top + r.height / 2);
      held.style.transform = 'translate(-50%, -50%) scale(.8)';
      setTimeout(() => { held.classList.remove('show'); tray.querySelector(`[data-food="${food}"]`)?.classList.remove('taken'); }, 360);
      S.food = null;
      api.setHover(S.over);
    }
  });

  function crumbs(food, x, y) {
    const colors = CRUMBS[food] || ['#c58b52'];
    for (let i = 0; i < 7; i++) {
      const c = document.createElement('i');
      c.className = 'crumb';
      c.style.left = `${x + rand(-10, 10)}px`;
      c.style.top = `${y + rand(-4, 6)}px`;
      c.style.background = pick(colors);
      c.style.setProperty('--dx', `${rand(-26, 26)}px`);
      c.style.setProperty('--dy', `${rand(18, 46)}px`);
      document.body.appendChild(c);
      setTimeout(() => c.remove(), 800);
    }
  }

  async function eat(food) {
    const W = SZ();
    const mx = MOUTH.x * W, my = stageTop() + MOUTH.y * W;
    // look straight at you, then the food goes to his mouth
    S.centerGaze = true;
    held.style.transition = 'left .3s ease, top .3s ease, transform .3s ease';
    placeHeld(mx, my);
    await wait(330);
    for (const k of [0.66, 0.33, 0]) {          // three bites
      held.style.transform = `translate(-50%, -50%) scale(${k})`;
      crumbs(food, mx, my);
      say(pick(['nom!', 'nom nom', 'mmm!']), 450);
      await wait(360);
    }
    held.classList.remove('show');
    tray.querySelector(`[data-food="${food}"]`)?.classList.remove('taken');
    S.food = null;
    S.eating = false;
    S.centerGaze = false;
    api.setHover(S.over);
    keepTray();
    await playClip('eat');                          // chew, swallow, lick lips
    await playClip('wag');                          // happy wiggle
  }

  // ----------------------------------------------------------- render
  function resize() {
    const d = window.devicePixelRatio || 1;
    canvas.width = Math.round(SZ() * d);
    canvas.height = Math.round(SZ() * d);
    gazeCanvas.width = fadeCanvas.width = gazeFrom.width = canvas.width;
    gazeCanvas.height = fadeCanvas.height = gazeFrom.height = canvas.height;
  }
  window.addEventListener('resize', () => { resize(); fitTray(); });
  resize();

  function drawShadow(w) {
    const W = canvas.width, H = canvas.height;
    const cx = W / 2, cy = H * GROUND_Y;
    const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, W * w);
    g.addColorStop(0, 'rgba(0,0,0,0.28)');
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.save();
    ctx.translate(cx, cy);
    ctx.scale(1, 0.12);
    ctx.translate(-cx, -cy);
    ctx.fillStyle = g;
    ctx.fillRect(0, cy - W * w, W, W * w * 2);
    ctx.restore();
  }

  function drawGaze(t) {
    // target grid position from the cursor's direction relative to his head
    const W = SZ();
    let tu = 2, tv = 1;
    if (!S.centerGaze) {
      const dx = S.cursor.x - HEAD.x * W;
      const dy = S.cursor.y - (stageTop() + HEAD.y * W);
      // Pointer on the pet itself (e.g. over the Menu pill): aiming at her own body is unstable (tiny hand
      // movements swing the target across her), so she looks at you instead, easing in near her body.
      const near = Math.hypot(dx / W, dy / W);
      const k = S.overDog ? 0 : Math.min(1, Math.max(0, (near - 0.12) / 0.18));
      tu = 2 + 2 * Math.tanh(dx / 380) * k;
      tv = 1 + Math.tanh(dy / 260) * k;
    }
    // Critically damped spring: snappy start, settles without overshoot.
    const dt = Math.min(0.05, (t - (S.lastGazeT || t)) / 1000);
    S.lastGazeT = t;
    const w = S.centerGaze ? 30 : 24;           // stiffness (higher = snappier)
    S.vu = (S.vu || 0) + (w * w * (tu - S.u) - 2 * w * (S.vu || 0)) * dt;
    S.vv = (S.vv || 0) + (w * w * (tv - S.v) - 2 * w * (S.vv || 0)) * dt;
    S.u = Math.min(4, Math.max(0, S.u + S.vu * dt));
    S.v = Math.min(2, Math.max(0, S.v + S.vv * dt));

    const smooth = S.sweepReady;
    if (smooth !== S.wasSmooth) {               // grid -> sweeps switch: fade once
      gfctx.clearRect(0, 0, gazeFrom.width, gazeFrom.height);
      gfctx.drawImage(gazeCanvas, 0, 0);
      S.cellAt = t;
      S.wasSmooth = smooth;
    }
    const lin = Math.min(1, (t - S.cellAt) / GAZE_FADE_MS);
    const a = lin * lin * (3 - 2 * lin);   // ease in-out
    gctx.clearRect(0, 0, gazeCanvas.width, gazeCanvas.height);
    gctx.globalCompositeOperation = 'lighter';
    if (a < 1) { gctx.globalAlpha = 1 - a; gctx.drawImage(gazeFrom, 0, 0); }

    if (smooth) {
      // Show the single nearest real frame (head and body from the same video
      // frame). Neighbouring frames are tiny steps, so switching between them
      // at display rate reads as smooth motion with no blur. A little
      // hysteresis stops flicker when the cursor sits on a boundary.
      const M = LOOK;
      const x = (S.u / 4) * (M.cols - 1);
      // M.v (newer pets): each row's height on the 0 (up) .. 2 (down) scale, e.g. 4 heights = [0, 0.5, 1, 2] (no
      // 'slightly down'), so level stays at eye level; older pets have evenly spaced rows
      const y = M.v && M.v.length === M.rows ? rowAt(M.v, S.v) : (S.v / 2) * (M.rows - 1);
      // hysteresis: a small hand tremor never flips between neighbouring frames (some neighbours come
      // from different clips and differ more, so a flip there reads as a glitch)
      const nc = S.lc != null && Math.abs(x - S.lc) < 0.85 ? S.lc : Math.round(x);
      const nr = S.lr != null && Math.abs(y - S.lr) < 0.75 ? S.lr : Math.round(y);
      S.lc = nc; S.lr = nr;
      S.gr = Math.round(S.v); S.gc = nc;
      const k = gazeCanvas.width / M.frame;
      const im = look[nr][nc];
      if (im) { gctx.globalAlpha = a; gctx.drawImage(im, M.x * k, M.y * k, M.w * k, M.h * k); }
    } else {
      // Before the sweeps load: snap to the nearest grid image (with a little
      // hysteresis) and crossfade from whatever is on screen.
      const nc = S.gcGrid != null && Math.abs(S.u - S.gcGrid) <= 0.6 ? S.gcGrid : Math.round(S.u);
      const nr = Math.abs(S.v - S.gr) > 0.6 ? Math.round(S.v) : S.gr;
      if (nr !== S.gr || nc !== S.gcGrid) {
        gfctx.clearRect(0, 0, gazeFrom.width, gazeFrom.height);
        gfctx.drawImage(gazeCanvas, 0, 0);
        S.cellAt = t;
      }
      S.gr = nr; S.gcGrid = nc;
      const im = gaze[S.gr]?.[S.gcGrid] || stills.sit;   // (generated pets have no 5x3 grid)
      if (im) { gctx.globalAlpha = a; gctx.drawImage(im, 0, 0, gazeCanvas.width, gazeCanvas.height); }
    }
    gctx.globalAlpha = 1;
    gctx.globalCompositeOperation = 'source-over';
    // gentle breathing
    const b = 1 + Math.sin(t / 600) * 0.006;
    const gy = canvas.height * GROUND_Y;
    ctx.save();
    ctx.translate(0, gy);
    ctx.scale(1, b);
    ctx.translate(0, -gy);
    ctx.drawImage(gazeCanvas, 0, 0);
    ctx.restore();
  }

  function frame(t) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const shadowState = S.clip ? CLIPS[S.clip].to : S.rest;
    drawShadow(SHADOW_W[shadowState] || 0.3);
    const fade = Math.min(1, (performance.now() - fadeStart) / FADE_MS);
    if (fade < 1) ctx.globalAlpha = fade;
    const clipFrame = S.clip && videos[S.clip].readyState >= 2 ? clipLayer(videos[S.clip]) : null;
    if (clipFrame) {
      dogLayer = clipFrame;
      ctx.drawImage(dogLayer, 0, 0, canvas.width, canvas.height);
    } else if (S.rest === 'sit') {
      drawGaze(t);
      dogLayer = gazeCanvas;
    } else if (stills[S.rest]) {
      // lying still: gentle breathing so he never looks frozen
      dogLayer = stills[S.rest];
      const b = 1 + Math.sin(t / 650) * 0.009;
      const gy = canvas.height * GROUND_Y;
      ctx.save();
      ctx.translate(0, gy);
      ctx.scale(1, b);
      ctx.translate(0, -gy);
      ctx.drawImage(dogLayer, 0, 0, canvas.width, canvas.height);
      ctx.restore();
    }
    if (fade < 1) {
      ctx.globalAlpha = 1 - fade;
      ctx.drawImage(fadeCanvas, 0, 0);
      ctx.globalAlpha = 1;
    }
    // keep the speech bubble / Zzz above his head
    // (kept inside the window so it isn't clipped at small sizes)
    const bw = bubble.offsetWidth, bh = bubble.offsetHeight;
    const W = SZ(), top = stageTop();
    const side = trayOpen() ? 0.27 * W : 0;   // tray is above his head: speak from beside it
    const bx = Math.min(W - bw / 2 - 2, Math.max(bw / 2 + 2, HEAD.x * W + side));
    const by = Math.max(bh + 2, top + ((S.rest === 'sit' ? HEAD.y : 0.66) - 0.08) * W);
    bubble.style.left = `${bx}px`;
    bubble.style.top = `${by}px`;
    zzz.style.left = `${0.74 * W}px`;
    zzz.style.top = `${top + 0.6 * W}px`;
    autonomy(performance.now());
    requestAnimationFrame(frame);
  }

  loadAssets().then(() => requestAnimationFrame(frame));

  // for automated checks
  window.__chunky = { S, act, CLIPS, videos };
})();
