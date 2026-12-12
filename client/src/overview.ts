import { gateText, worldGates } from './gates';
import { biomeLabels, mapBounds, overviewFits, type Biome, type OverviewRegion, type Player, type Point, type World } from './protocol';

const svgNS = 'http://www.w3.org/2000/svg';
const colors: Record<Biome, string> = {
  forest: '#3c7f64', meadow: '#87a55e', mountain: '#8e8c9f', wetland: '#3a8b9c',
  desert: '#bc8a50', snow: '#b0c9d6', mystic: '#8f6ab3',
};
function svg(tag: string, attrs: Record<string, string | number>, label?: string) {
  const element = document.createElementNS(svgNS, tag);
  for (const [k,v] of Object.entries(attrs)) element.setAttribute(k, String(v));
  if (label) element.textContent = label;
  return element;
}

export function mountOverview(onFollow: (id: string) => void, stopMoving: () => void, openLocal?:()=>boolean) {
  const dialog = document.querySelector<HTMLDialogElement>('#overview-dialog')!;
  const openButton = document.querySelector<HTMLButtonElement>('[data-testid=open-overview]')!;
  const closeButton = dialog.querySelector<HTMLButtonElement>('[data-testid=close-overview]')!;
  const map = dialog.querySelector<SVGSVGElement>('svg')!;
  const list = dialog.querySelector<HTMLOListElement>('ol')!;
  const follow = dialog.querySelector<HTMLButtonElement>('[data-testid=overview-follow]')!;
  const legend = dialog.querySelector<HTMLElement>('[data-testid=overview-scale]')!;
  const gateSection = dialog.querySelector<HTMLElement>('[data-testid=overview-gates]')!;
  const gateList = gateSection.querySelector('ul')!;
  const planet = dialog.querySelector<HTMLElement>('[data-testid=planet-dna]')!;
  const planetTitle = planet.querySelector('h3')!;
  const planetPhysical = planet.querySelector<HTMLElement>('[data-testid=planet-physical]')!;
  const planetDomain = planet.querySelector<HTMLElement>('[data-testid=planet-domain]')!;
  let planetRequest: Promise<void> | undefined;
  async function loadPlanet() {
    try {
      // One small metadata document on first atlas open; legacy worlds can omit it.
      const res = await fetch('/api/v1/planet', { credentials: 'omit', signal: AbortSignal.timeout(4000) });
      if (!res.ok) {
        if (res.status !== 404) planetRequest = undefined;
        return;
      }
      const p = await res.json();
      const width = p?.domain?.width, height = p?.domain?.height;
      const activeWidth = p?.operatingDomain?.width, activeHeight = p?.operatingDomain?.height;
      if (p?.version !== 1 || p?.topology !== 'bounded-local-v1' || p.wrap !== false
          || typeof p.name !== 'string' || p.name.length > 40 || !p.name
          || ![p.equatorialCircumferenceM, p.tileEdgeMm, p.equatorTiles,
              width, height, activeWidth, activeHeight].every(n => Number.isSafeInteger(n) && n > 0)
          || activeWidth > width || activeHeight > height) return;
      const fmt = new Intl.NumberFormat('cs-CZ');
      planetTitle.textContent = p.name + ' · Planet DNA';
      planetPhysical.textContent = fmt.format(p.equatorialCircumferenceM / 1000) + ' km po rovníku · '
        + fmt.format(p.tileEdgeMm / 10) + ' cm na pole';
      planetDomain.textContent = 'Atlas ' + activeWidth + ' × ' + activeHeight + ' polí v pevném limitu '
        + width + ' × ' + height + '. Místní výřez, zatím bez oběhnutí planety.';
      planet.hidden = false;
    } catch {
      planetRequest = undefined; // Retry only on the next explicit atlas open.
    }
  }
  let world: World | undefined;
  let regions: OverviewRegion[] = [], players: Player[] = [], self = '', followed = '';
  let zoom = 1, center: Point = { x: 0, y: 0 };
  let drag: { pointer: number; x: number; y: number } | undefined;

  const bounds = () => mapBounds(world);
  const ai = () => players.find(p => p.kind === 'ai' && p.id === followed)
    ?? players.find(p => p.kind === 'ai' && (p.role === 'mayor' || /gemma/i.test(p.nickname)))
    ?? players.find(p => p.kind === 'ai');
  function render() {
    if (!world || !dialog.open) return;
    const { width, height, minX, minY } = bounds(), w = width / zoom, h = height / zoom;
    const x = Math.max(minX, Math.min(minX + width - w, center.x - w / 2));
    const y = Math.max(minY, Math.min(minY + height - h, center.y - h / 2));
    map.setAttribute('viewBox', `${x} ${y} ${w} ${h}`);
    map.dataset.zoom = String(zoom);
    const tiles = [{ id: 'village', x: 0, y: 0, width: world.width,
      height: world.height, name: world.name, discovered: true } as OverviewRegion, ...regions];
    const shapes: SVGElement[] = [], names: HTMLLIElement[] = [];
    for (const r of tiles) {
      const label = r.name || (r.biome ? biomeLabels[r.biome] : 'Objevená oblast');
      const footprint = svg('rect', { x: r.x, y: r.y, width: r.width, height: r.height,
        fill: r.biome ? colors[r.biome] : '#5d547c', class: 'overview-region', 'data-area': r.id });
      footprint.append(svg('title', {}, `${label}: ${r.width} × ${r.height}`));
      shapes.push(footprint, svg('text', { x: r.x + r.width / 2, y: r.y + r.height / 2,
        'text-anchor': 'middle', 'dominant-baseline': 'central',
        'font-size': Math.max(1.05, Math.min(2.6, (r.width - .7) / (label.length * .63))) }, label));
      const li = document.createElement('li');
      li.textContent = `${label} · ${r.width} × ${r.height}`;
      names.push(li);
    }
    const returns = worldGates(world).filter(g => g.returning);
    gateSection.hidden = !returns.length;
    gateList.replaceChildren(...returns.map(gate => {
      const row = document.createElement('li');
      row.textContent = `${gate.road}: ${gateText(gate)} → X ${gate.toX} / Y ${gate.toY}`;
      return row;
    }));
    for (const g of returns) {
      // Only draw over tiles in the currently disclosed atlas; the gate
      // coordinates themselves are already published in the welcome packet.
      if (!tiles.some(r => g.x >= r.x && g.x < r.x + r.width && g.y >= r.y && g.y < r.y + r.height)) continue;
      const gx = g.x + .5, gy = g.y + .5;
      const marker = svg('path', {
        d: `M ${gx} ${gy-1.6} l 1.6 1.6 -1.6 1.6 -1.6 -1.6 z`,
        fill: '#fff2aa', stroke: '#283045', 'stroke-width': '.4', 'data-return-gate': g.road,
      });
      marker.append(svg('title', {}, `${g.road}: ${gateText(g)}`));
      shapes.push(marker);
    }
    for (const p of players) {
      if (p.id !== self && p.kind !== 'ai') continue;
      if (p.x < minX || p.y < minY || p.x >= minX + width || p.y >= minY + height) continue;
      const marker = svg('circle', { cx: p.x + .5, cy: p.y + .5, r: 1.15,
        fill: p.id === self ? '#ffdb91' : '#9af7df', class: 'overview-marker',
        'data-kind': p.id === self ? 'self' : 'ai' });
      marker.append(svg('title', {}, p.id === self ? 'Tvoje poloha' : p.nickname));
      shapes.push(marker);
    }
    map.replaceChildren(...shapes);
    list.replaceChildren(...names);
    legend.textContent = `${width} × ${height} polí · ${Math.round(zoom * 100)} %`;
    const actor = ai();
    follow.hidden = !actor;
    follow.textContent = actor ? `Sledovat: ${actor.nickname}` : '';
  }
  function fit() {
    const { width, height, minX, minY } = bounds();
    zoom = 1; center = { x: minX + width / 2, y: minY + height / 2 }; render();
  }
  function adjust(by: number) {
    if (zoom === 1 && by > 1) {
      const me = players.find(p => p.id === self);
      if (me) center = { x: me.x + .5, y: me.y + .5 };
    }
    zoom = Math.max(1, Math.min(6, zoom * by));
    render();
  }
  function move(dx: number, dy: number) {
    const { width, height, minX, minY } = bounds();
    center.x = Math.min(minX + width, Math.max(minX, center.x + dx));
    center.y = Math.min(minY + height, Math.max(minY, center.y + dy));
    render();
  }
  function openWorld() {
    if (!world || document.querySelector('dialog[open]')) return;
    stopMoving(); dialog.showModal(); fit(); closeButton.focus();
    planetRequest ??= loadPlanet();
  }
  openButton.addEventListener('click', () => { if (!openLocal?.()) openWorld(); });
  closeButton.addEventListener('click', () => dialog.close());
  dialog.querySelector('[data-testid=overview-zoom-in]')!.addEventListener('click', () => adjust(1.5));
  dialog.querySelector('[data-testid=overview-zoom-out]')!.addEventListener('click', () => adjust(1 / 1.5));
  dialog.querySelector('[data-testid=overview-fit]')!.addEventListener('click', fit);
  follow.addEventListener('click', () => {
    const actor = ai();
    if (!actor) return;
    dialog.close(); onFollow(actor.id);
  });
  map.addEventListener('wheel', event => { event.preventDefault(); adjust(event.deltaY < 0 ? 1.25 : .8); }, { passive: false });
  map.addEventListener('keydown', event => {
    const arrows: Record<string, [number, number]> = { ArrowRight: [2,0], ArrowLeft: [-2,0], ArrowDown: [0,2], ArrowUp: [0,-2] };
    const delta = arrows[event.key];
    if (delta) { event.preventDefault(); event.stopPropagation(); move(...delta); }
  });
  map.addEventListener('pointerdown', event => {
    if (!event.isPrimary) return;
    drag = { pointer: event.pointerId, x: event.clientX, y: event.clientY };
    map.setPointerCapture(event.pointerId);
  });
  map.addEventListener('pointermove', event => {
    if (!drag || drag.pointer !== event.pointerId) return;
    const { width, height } = bounds();
    const scale = Math.max(width / map.clientWidth, height / map.clientHeight) / zoom;
    move((drag.x - event.clientX) * scale, (drag.y - event.clientY) * scale);
    drag.x = event.clientX; drag.y = event.clientY;
  });
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) map.addEventListener(name, () => { drag = undefined; });
  return {
    openWorld,
    setWorld(next: World | undefined) {
      world = next; regions = []; players = []; followed = '';
      openButton.hidden = !next?.genesis;
      if (!next && dialog.open) dialog.close();
      fit();
    },
    setRegions(next: OverviewRegion[]) {
      regions = world ? next.filter(r => overviewFits(r, world!)) : [];
      render();
    },
    setPlayers(next: Player[], own: string, following: string) {
      players = next; self = own; followed = following; render();
    },
  };
}
