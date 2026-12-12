export type Direction = 'left' | 'right' | 'up' | 'down';
type Panel = 'chat' | 'inventory' | 'tools';

const select = <T extends HTMLElement = HTMLElement>(query: string) => document.querySelector<T>(query)!;
const byTest = (id: string) => select<HTMLButtonElement>(`[data-testid="${id}"]`);
const editor = 'input, textarea, select, [contenteditable]:not([contenteditable=false])';

export function mountGameMode(options: {
  canvas: HTMLElement;
  stop: () => void;
  steer: (direction?: Direction) => void;
  action: () => void;
  startFire?: () => boolean;
  stopFire?: () => void;
  unlockLook?: () => boolean;
  suspendLook?: () => void;
}) {
  const root = document.documentElement;
  const enterButton = byTest('mode-enter');
  const hud = select('#mode-hud');
  const joystick = select('#mode-joystick');
  const knob = select('#mode-knob');
  const rotate = select('#mode-rotate');
  const action = byTest('mode-action');
  const message = select('#mode-feedback');
  const touch = matchMedia('(any-pointer: coarse)');
  const landscape = matchMedia('(orientation: landscape)');
  const viewport = window.visualViewport;
  const tabs: Panel[] = ['chat', 'inventory', 'tools'];
  const controls = tabs.map(key => byTest('mode-' + key));
  const atlas = byTest('mode-map');
  const originalAtlas = byTest('open-overview');
  const inventory = select<HTMLDetailsElement>('[data-testid=civilization-panel]');
  const players = select('#presence');
  const playersHome = players.parentElement!;
  const tools = select('#mode-world-tools');
  const chatLog = select('#chat-log');
  const title = select('#mode-location');
  const spot = select('#mode-position');

  let active = false;
  let native = false;
  let requestPending = false;
  let lockPending = false;
  let lockHeld = false;
  let online = false;
  let panel: Panel | undefined;
  let pointer: number | undefined;
  let actionPointer: number | undefined, firingPointer: number | undefined;
  let handledAction: number | undefined;
  let direction: Direction | undefined;
  let centerX = 0, centerY = 0, radius = 1;
  let beforeScrollX = 0, beforeScrollY = 0;
  let returningHistory = false;
  let hadInventoryOpen = false;
  const historyMark = 'xlopGameMode';

  function stopJoystick() {
    const id = pointer;
    pointer = undefined;
    direction = undefined;
    knob.style.removeProperty('transform');
    if (id !== undefined && joystick.hasPointerCapture(id)) joystick.releasePointerCapture(id);
  }

  function layout() {
    if (!active) return;
    rotate.hidden = !(touch.matches && !landscape.matches);
    // Keep chat and modal forms within the unobscured viewport when a keyboard
    // overlays the layout viewport. Don't interfere with normal pinch zoom.
    if (viewport && viewport.scale === 1 && document.activeElement?.matches(editor)) {
      root.dataset.gameEditing = 'true';
      root.style.setProperty('--mode-height', `${Math.round(viewport.height)}px`);
      root.style.setProperty('--mode-top', `${Math.round(viewport.offsetTop)}px`);
    } else {
      delete root.dataset.gameEditing;
      root.style.removeProperty('--mode-height');
      root.style.removeProperty('--mode-top');
    }
  }

  function setPanel(next?: Panel, focus = true) {
    if (!active && next) return;
    const previous = panel;
    panel = next;
    if (next) root.dataset.gamePanel = next;
    else delete root.dataset.gamePanel;
    if (next === 'inventory') inventory.open = true;
    if (next === 'chat') chatLog.scrollTop = chatLog.scrollHeight;
    controls.forEach((b, i) => b.setAttribute('aria-expanded', String(tabs[i] === next)));
    if (previous !== next) {
      actionPointer = undefined;
      options.stop();
      options.suspendLook?.();
    }
    if (focus && previous !== next) {
      // Focus a toggle rather than the chat field, so the phone keyboard is optional.
      (next ? controls[tabs.indexOf(next)] : options.canvas).focus({ preventScroll: true });
    }
  }

  function unlock() {
    if (lockHeld) {
      try { screen.orientation.unlock(); } catch { /* Optional browser API. */ }
      lockHeld = false;
    }
  }

  function leave(fromHistory = false) {
    if (!active) return;
    options.stop();
    actionPointer = undefined;
    options.suspendLook?.();
    setPanel(undefined, false);
    active = false;
    if (inventory.open !== hadInventoryOpen) inventory.open = hadInventoryOpen;
    unlock();
    if (document.fullscreenElement === root) void document.exitFullscreen().catch(() => {});
    native = false;
    hud.hidden = true;
    playersHome.insertBefore(players, select('#feedback'));
    delete root.dataset.gameMode;
    delete root.dataset.gameEditing;
    root.style.removeProperty('--mode-height');
    root.style.removeProperty('--mode-top');
    if (!fromHistory && history.state?.[historyMark] === true) {
      returningHistory = true;
      history.back();
    }
    const restoreScroll = () => window.scrollTo(beforeScrollX, beforeScrollY);
    restoreScroll();
    if (!enterButton.hidden) enterButton.focus({ preventScroll: true });
  }

  async function enter() {
    if (active || !online || requestPending || returningHistory) return;
    active = true;
    beforeScrollX = scrollX;
    beforeScrollY = scrollY;
    hadInventoryOpen = inventory.open;
    options.stop();
    options.suspendLook?.();
    root.dataset.gameMode = 'true';
    hud.hidden = false;
    tools.append(players);
    layout();
    options.canvas.focus({ preventScroll: true });
    try { history.pushState({ ...history.state, [historyMark]: true }, ''); } catch { /* Embedded browser. */ }
    if (!document.fullscreenEnabled || !root.requestFullscreen || document.fullscreenElement) return;
    requestPending = true;
    try {
      await root.requestFullscreen();
      if (!active) {
        if (document.fullscreenElement === root) await document.exitFullscreen();
        return;
      }
      native = document.fullscreenElement === root;
      if (native && touch.matches && !lockPending) {
        // Orientation lock is not yet in the TS DOM declarations on all targets.
        const orientation = screen.orientation as ScreenOrientation & { lock?: (mode: 'landscape') => Promise<void> };
        if (orientation?.lock) {
          lockPending = true;
          try {
            await orientation.lock('landscape');
            lockHeld = true;
            if (!active || !native) unlock();
          } finally { lockPending = false; }
        }
      }
    } catch { /* CSS mode and the rotate hint remain usable. */ }
    finally { requestPending = false; }
  }

  function point(event: PointerEvent) {
    const x = event.clientX - centerX, y = event.clientY - centerY;
    const length = Math.hypot(x, y);
    const scale = length ? Math.min(1, radius / length) : 1;
    knob.style.transform = `translate(${x * scale}px,${y * scale}px)`;
    const ax = Math.abs(x), ay = Math.abs(y);
    let next: Direction | undefined;
    if (length >= radius * .32) {
      // Small axis hysteresis avoids jitter when a thumb crosses a diagonal.
      const wasHorizontal = direction === 'left' || direction === 'right';
      const wasVertical = direction === 'up' || direction === 'down';
      const horizontal = ax === ay ? wasHorizontal : ax > ay;
      const preferX = wasHorizontal && ax * 1.18 >= ay ? true :
        wasVertical && ay * 1.18 >= ax ? false : horizontal;
      next = preferX ? (x < 0 ? 'left' : 'right') : (y < 0 ? 'up' : 'down');
    }
    if (next !== direction) { direction = next; options.steer(next); }
  }

  joystick.addEventListener('pointerdown', event => {
    if (!active || !online || panel || pointer !== undefined ||
        (event.pointerType === 'mouse' && event.button !== 0)) return;
    event.preventDefault();
    options.stop();
    const box = joystick.getBoundingClientRect();
    centerX = box.x + box.width / 2;
    centerY = box.y + box.height / 2;
    radius = box.width * .32;
    pointer = event.pointerId;
    joystick.setPointerCapture(pointer);
    point(event);
  });
  joystick.addEventListener('pointermove', event => {
    if (event.pointerId === pointer) point(event);
  });
  const end = (event: PointerEvent) => { if (event.pointerId === pointer) options.stop(); };
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture'] as const) {
    joystick.addEventListener(type, end);
  }

  enterButton.addEventListener('click', () => void enter());
  byTest('mode-exit').addEventListener('click', () => leave());
  atlas.addEventListener('click', () => {
    setPanel(undefined, false);
    originalAtlas.click();
  });
  controls.forEach((b, i) => b.addEventListener('click', () => setPanel(panel === tabs[i] ? undefined : tabs[i])));
  const runAction = () => { if (active && online && !panel) options.action(); };
  // Browsers need not synthesize a click for a second finger. Handle that
  // completed tap separately from the joystick, without duplicating a click
  // on browsers that deliver one. Ordinary mouse/keyboard clicks stay native.
  action.addEventListener('pointerdown', event => {
    handledAction = undefined;
    if (firingPointer!==undefined) return;
    if (event.button===0 && active && online && !panel && options.startFire?.()) {
      firingPointer=event.pointerId; action.setPointerCapture(event.pointerId); return;
    }
    if (event.pointerType === 'touch' && (pointer !== undefined || !event.isPrimary)) {
      actionPointer = event.pointerId;
    }
  });
  function releaseFire(event: PointerEvent) {
    if (event.pointerId!==firingPointer) return false;
    firingPointer=undefined; options.stopFire?.(); return true;
  }
  action.addEventListener('pointerup', event => {
    if (releaseFire(event)) { handledAction=event.pointerId; return; }
    if (actionPointer !== event.pointerId) return;
    actionPointer = undefined;
    handledAction = event.pointerId;
    const rect = action.getBoundingClientRect();
    if (event.clientX >= rect.left && event.clientX <= rect.right &&
        event.clientY >= rect.top && event.clientY <= rect.bottom) runAction();
  });
  action.addEventListener('lostpointercapture',releaseFire);
  action.addEventListener('pointercancel', event => {
    releaseFire(event);
    if (actionPointer === event.pointerId) actionPointer = undefined;
  });
  action.addEventListener('click', event => {
    if (event instanceof PointerEvent && event.pointerId === handledAction) return;
    runAction();
  });
  window.addEventListener('blur', () => { actionPointer = firingPointer = undefined; options.stopFire?.(); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { actionPointer = firingPointer = undefined; options.stopFire?.(); }
  });
  for (const proxy of document.querySelectorAll<HTMLButtonElement>('[data-mode-proxy]')) {
    proxy.addEventListener('click', () => {
      setPanel(undefined, false);
      byTest(proxy.dataset.modeProxy!).click();
    });
  }
  window.addEventListener('popstate', () => {
    returningHistory = false;
    if (active) leave(true);
    // Forward into an obsolete entry does not reactivate fullscreen.
    if (!active && history.state?.[historyMark] === true) {
      const { [historyMark]: _, ...state } = history.state;
      history.replaceState(state, '');
    }
  });
  document.addEventListener('fullscreenchange', () => {
    if (document.fullscreenElement === root && active) native = true;
    else if (active && native) leave();
  });
  document.addEventListener('focusin', event => {
    if (!active) return;
    if ((event.target as HTMLElement).matches(editor)) options.stop();
    layout();
  });
  document.addEventListener('focusout', () => { if (active) queueMicrotask(layout); });
  viewport?.addEventListener('resize', layout);
  viewport?.addEventListener('scroll', layout);
  window.addEventListener('resize', () => { if (active) { options.stop(); layout(); } });
  landscape.addEventListener('change', layout);
  window.addEventListener('keydown', event => {
    if (!active || event.defaultPrevented || document.querySelector('dialog[open]')) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      if (options.unlockLook?.()) return;
      if (panel) setPanel(undefined); else leave();
    } else if (event.code === 'KeyE' && !panel && !event.repeat && !event.altKey && !event.ctrlKey &&
               !event.metaKey && !(event.target as HTMLElement).matches(editor)) {
      if (!options.startFire?.()) action.click();
      event.preventDefault();
    }
  });

  return {
    active: () => active,
    blocksMove: () => !!panel,
    hasPointer: () => pointer !== undefined,
    stopJoystick,
    showInventory: () => setPanel('inventory'),
    status(status: string) {
      online = status === 'online';
      enterButton.hidden = !online;
      joystick.inert = !online;
      action.disabled = !online;
      if (!online) actionPointer = undefined;
      if (status === 'offline') leave();
    },
    location(name: string, coords: string) {
      if (title.textContent !== name) title.textContent = name;
      if (spot.textContent !== coords) spot.textContent = coords;
      atlas.disabled = originalAtlas.hidden;
    },
    feedback(text: string) {
      message.hidden = !text;
      if (message.textContent !== text) message.textContent = text;
    },
  };
}
