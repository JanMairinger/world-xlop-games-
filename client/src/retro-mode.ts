import type { Direction } from './game-mode';
import type { Civilization, DreamCombatState, DreamState, Player, Point, Region, World } from './protocol';
import { clampPitch, relativeDirection, settings, wrapHeading, type Quality } from './retro-model';
import type { RetroRenderer } from './retro-renderer';
import { adjacent, cardinalStart, WALK_TRAVEL, walkTravel } from './walk';

const edit = 'input, textarea, select, [contenteditable]:not([contenteditable=false])';

export function mountRetro(options: {
  host: HTMLElement;
  regions: () => Iterable<Region>;
  resumeClassic: (active: boolean) => void;
  stop: () => void;
  feedback: (text: string) => void;
  blocksLook: () => boolean;
  action: () => void;
  cameraChanged?: (active:boolean,heading:number)=>void;
}) {
  const root = document.documentElement;
  const buttons = [...document.querySelectorAll<HTMLButtonElement>('[data-retro-toggle]')];
  const qualityControl = document.querySelector<HTMLSelectElement>('#retro-quality')!;
  const qualityLabel = document.querySelector<HTMLElement>('.retro-quality')!;
  const reset = document.querySelector<HTMLButtonElement>('#retro-level')!;
  const compass = document.querySelector<HTMLElement>('#retro-compass')!;
  const crosshair = document.querySelector<HTMLElement>('#retro-crosshair')!;
  const loading = document.querySelector<HTMLElement>('#retro-loading')!;
  const observer = new ResizeObserver(() => queue());
  let world: World | undefined, players: readonly Player[] = [], self = '', avatar: Player | undefined;
  let civilization: Civilization | undefined, quest: Point | undefined, dream: DreamState | undefined;
  let combat: DreamCombatState | undefined;
  let following = false, online = false;
  let renderer: RetroRenderer | undefined, pending = false, generation = 0;
  let pointer: number | undefined, lastX = 0, lastY = 0, lockRequested = false;
  let heading = 0, pitch = 0, lastCompass = '';
  let quality: Quality = matchMedia('(any-pointer: coarse)').matches ? 'low' : 'normal';
  let previous: Point | undefined, target: Point | undefined, position: Point | undefined;
  let travelStart = -Infinity, travelDuration = WALK_TRAVEL;
  let raf = 0, frameTime = -Infinity;

  qualityControl.value = quality;

  function ready() { return online && !following && !!world && !!avatar; }
  function ui() {
    for (const button of buttons) {
      button.disabled = pending || !(renderer || ready());
      button.setAttribute('aria-pressed', String(!!renderer));
      const label = renderer ? '2D Classic' : '3D Adventure (experimentální)';
      button.title = ready() || renderer ? label : '3D je dostupné při pohledu za svou postavu.';
      button.setAttribute('aria-label', label);
      button.textContent = button.dataset.retroToggle === 'hud' ? (renderer ? '2D' : '3D') : label;
      button.hidden = !online && !renderer;
    }
    qualityLabel.hidden = reset.hidden = !renderer;
    compass.hidden = crosshair.hidden = !renderer;
  }

  function cancelFrame() {
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
  }

  function queue() {
    if (renderer && online && !raf && !document.hidden) raf = requestAnimationFrame(frame);
  }

  function frame(now: number) {
    raf = 0;
    if (!renderer || !online || !target || document.hidden) return;
    if (now - frameTime < 1000 / settings[quality].fps - 1) { queue(); return; }
    frameTime = now;
    const t = previous ? Math.min(1, Math.max(0, (now - travelStart) / travelDuration)) : 1;
    if (previous && t < 1) {
      position = { x: previous.x + (target.x-previous.x)*t, y: previous.y + (target.y-previous.y)*t };
    } else { position = target; previous = undefined; }
    try {
      const frame = renderer.render(position, heading, pitch, players, self, quality);
      loading.hidden = !online || !frame?.missing;
      if (frame?.pending) queue();
      const cardinal = ['S', 'V', 'J', 'Z'][Math.round(heading * 2 / Math.PI) % 4];
      if (cardinal !== lastCompass) {
        compass.textContent = cardinal;
        compass.title = ['Sever','Východ','Jih','Západ'][Math.round(heading * 2 / Math.PI) % 4];
        lastCompass = cardinal;
      }
    } catch { abort('3D přestalo vykreslovat. Pokračuješ ve 2D.'); return; }
    if (previous || renderer.combatMotion()) queue();
  }

  function stopLook() {
    const id = pointer;
    pointer = undefined;
    if (id !== undefined && renderer?.canvas.hasPointerCapture(id)) renderer.canvas.releasePointerCapture(id);
  }

  function unlock() {
    if (renderer && document.pointerLockElement === renderer.canvas) {
      document.exitPointerLock();
      return true;
    }
    return false;
  }

  function abort(message = '', focus = true) {
    if (!renderer && !pending) return;
    generation++;
    pending = false;
    options.stop();
    unlock();
    cancelFrame();
    observer.disconnect();
    const converted = renderer;
    renderer = undefined;
    if (converted) options.cameraChanged?.(false,0);
    converted?.destroy();
    previous = target = position = undefined;
    delete root.dataset.retroView;
    loading.hidden = true;
    if (converted) options.resumeClassic(true);
    ui();
    if (focus) options.host.focus({ preventScroll: true });
    if (message) options.feedback(message);
  }

  function canLook() {
    return !!renderer && online && !document.hidden && !options.blocksLook() &&
      !document.querySelector('dialog[open]') && !document.activeElement?.matches(edit);
  }

  function look(yaw: number, tilt: number) {
    if (!canLook() || !Number.isFinite(yaw) || !Number.isFinite(tilt)) return;
    const nextYaw = yaw ? wrapHeading(heading + yaw) : heading;
    const nextPitch = clampPitch(pitch + tilt);
    if (nextYaw === heading && nextPitch === pitch) return;
    heading = nextYaw;
    pitch = nextPitch;
    options.cameraChanged?.(true,heading);
    queue();
  }

  function level() {
    if (!renderer || !pitch) return;
    pitch = 0;
    queue();
  }

  function controls(canvas: HTMLCanvasElement) {
    canvas.addEventListener('pointerdown', event => {
      if (!canLook() || pointer !== undefined || event.button !== 0 || document.pointerLockElement === canvas) return;
      const view = canvas.getBoundingClientRect();
      if (event.pointerType === 'touch' && event.clientX < view.left + .44 * view.width) return;
      event.preventDefault();
      pointer = event.pointerId;
      lastX = event.clientX; lastY = event.clientY;
      canvas.setPointerCapture(pointer);
      if (event.pointerType === 'mouse' && canvas.requestPointerLock && !lockRequested) {
        lockRequested = true;
        try {
          const result = canvas.requestPointerLock();
          // Some implementations return void. Drag-to-look stays available.
          if (result) void Promise.resolve(result).catch(() => {}).finally(() => { lockRequested = false; });
          else lockRequested = false;
        } catch { lockRequested = false; }
      }
    });
    canvas.addEventListener('pointermove', event => {
      if (event.pointerId !== pointer || document.pointerLockElement === canvas) return;
      if (!canLook()) { stopLook(); return; }
      const dx = event.clientX - lastX, dy = event.clientY - lastY;
      lastX = event.clientX; lastY = event.clientY;
      // Upward movement lifts the view for touch and mouse drag alike.
      look(dx * .009, -dy * .009);
    });
    for (const type of ['pointerup','pointercancel','lostpointercapture'] as const) {
      canvas.addEventListener(type, event => { if (pointer === event.pointerId) stopLook(); });
    }
  }

  async function toggle() {
    if (renderer) { abort(''); return; }
    if (pending || !ready() || !world || !avatar) return;
    const map = world, current = ++generation;
    options.stop();
    pending = true;
    ui();
    try {
      const module = await import('./retro-renderer');
      if (generation !== current || world !== map || !ready() || !avatar) return;
      const view = module.makeRetroRenderer(options.host, map, () =>
        abort('3D ztratilo přístup ke grafice. Pokračuješ ve 2D.'));
      renderer = view;
      for (const region of options.regions()) view.setRegion(region);
      view.setOverlays(civilization, quest);
      view.setDream(dream);
      view.setCombat(combat);
      heading = pitch = 0; options.cameraChanged?.(true,heading); frameTime = travelStart = -Infinity;
      position = target = { x: avatar.x, y: avatar.y };
      root.dataset.retroView = 'true';
      controls(view.canvas);
      observer.observe(options.host);
      options.resumeClassic(false);
      options.feedback('');
      options.host.focus({ preventScroll: true });
      queue();
    } catch (error) {
      console.warn('XLOP 3D initialization:', error);
      abort('WebGL se nepodařilo spustit. Pokračuješ ve 2D.');
    }
    finally { if (generation === current) { pending = false; ui(); } }
  }

  for (const button of buttons) button.addEventListener('click', () => void toggle());
  reset.addEventListener('click', level);
  qualityControl.addEventListener('change', () => {
    quality = qualityControl.value === 'low' ? 'low' : 'normal';
    queue();
  });
  document.addEventListener('pointerlockchange', () => {
    if (document.pointerLockElement?.classList.contains('retro-canvas')) {
      if (!renderer || document.pointerLockElement !== renderer.canvas || !canLook()) document.exitPointerLock();
      else stopLook();
    }
  });
  document.addEventListener('mousemove', event => {
    if (renderer && document.pointerLockElement === renderer.canvas) look(event.movementX * .0035, -event.movementY * .0035);
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { unlock(); stopLook(); cancelFrame(); }
    else queue();
  });
  window.addEventListener('blur', () => { unlock(); stopLook(); });
  document.addEventListener('fullscreenchange', () => { unlock(); stopLook(); });
  document.addEventListener('focusin', event => {
    if ((event.target as HTMLElement).matches(edit)) { unlock(); stopLook(); }
  });

  return {
    active: () => !!renderer,
    suspend() { unlock(); stopLook(); },
    unlock,
    move(direction: Direction) { return renderer ? relativeDirection(direction, heading) : direction; },
    beforeKey(event: KeyboardEvent, fullscreen: boolean) {
      if (!renderer || !canLook() || event.altKey || event.ctrlKey || event.metaKey) return false;
      if (event.code === 'ArrowLeft' || event.code === 'ArrowRight' || event.code === 'KeyQ' || event.code === 'KeyR') {
        look((event.code === 'ArrowLeft' || event.code === 'KeyQ' ? -1 : 1) * Math.PI / (event.repeat ? 28 : 12), 0);
        return true;
      }
      if (event.code === 'PageUp' || event.code === 'PageDown') {
        look(0, (event.code === 'PageUp' ? 1 : -1) * Math.PI / (event.repeat ? 36 : 18));
        return true;
      }
      if (event.code === 'Home') { level(); return true; }
      if (event.code === 'KeyE' && !fullscreen && !event.repeat) { options.action(); return true; }
      if (event.key === 'Escape' && !fullscreen) {
        if (!unlock()) abort();
        return true;
      }
      return false;
    },
    setWorld(next: World | undefined) {
      if (world !== next) { abort('', false); world = next; }
      ui();
    },
    setRegion(region: Region) { renderer?.setRegion(region); queue(); },
    removeRegion(id: string) { renderer?.removeRegion(id); queue(); },
    clearRegions() { renderer?.clearRegions(); queue(); },
    setCivilization(next?: Civilization) { civilization = next; renderer?.setOverlays(civilization,quest); queue(); },
    setDream(next?: DreamState) { dream = next; renderer?.setDream(next); queue(); },
    setCombat(next?: DreamCombatState) { combat=next; renderer?.setCombat(next); queue(); },
    swingCombat() { renderer?.swingCombat(); },
    setQuest(next?: Point) { quest = next; renderer?.setOverlays(civilization,quest); queue(); },
    setPlayers(next: readonly Player[], id: string) {
      players = next; self = id;
      avatar = players.find(p => p.id === self);
      if (renderer && avatar && (avatar.x !== target?.x || avatar.y !== target?.y)) {
        previous = target && position && adjacent(target, avatar) ? cardinalStart(position, target, avatar) : undefined;
        target = { x: avatar.x, y: avatar.y };
        const now = performance.now();
        travelDuration = walkTravel(travelStart, now);
        travelStart = previous ? now : -Infinity;
      }
      queue(); ui();
    },
    status(next: string) {
      online = next === 'online';
      if (next === 'offline') { combat=undefined; abort('', false); }
      else if (!online) { unlock(); stopLook(); cancelFrame(); renderer?.clearRegions(); loading.hidden = true; }
      else queue();
      ui();
    },
    follow(id: string) {
      following = !!id;
      if (following) abort('Sledování postavy používá 2D mapu.');
      ui();
    },
  };
}
