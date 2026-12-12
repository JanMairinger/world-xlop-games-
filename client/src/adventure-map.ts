import './adventure-map.css';
import type { AdventureModel, AdventureTarget } from './adventure-nav';
import type { Point, Region } from './protocol';

const SVG = 'http://www.w3.org/2000/svg';
const kinds: Record<AdventureTarget['kind'], string> = {
  treasure: 'Poklad',
  witness: 'Postava', gate: 'Brána', entry: 'Průchod', exit: 'Návrat', finale: 'Místo',
};
const states: Record<AdventureTarget['status'], string> = {
  missing: 'Nenalezeno', found: 'Navštíveno', locked: 'Zamčeno',
  ready: 'Dostupné', complete: 'Splněno',
};
const tileKind: Record<string, string> = {
  '.': 'ground', '#': 'wall', T: 'tree', '~': 'water', '=': 'path',
};
type Bounds = Point & { width: number; height: number };
type Options = {
  choose: (id: string) => void; stop: () => void; focus: () => void;
  openAtlas: () => void; regions: () => Iterable<Region>;
};

function element<K extends keyof HTMLElementTagNameMap>(
  tag: K, className?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const result = document.createElement(tag);
  if (className) result.className = className;
  if (text) result.textContent = text;
  return result;
}

const test = <T extends HTMLElement | SVGElement>(node: T, id: string) => {
  node.dataset.testid = id;
  return node;
};

function button(label: string, className?: string) {
  const result = element('button', className, label);
  result.type = 'button';
  return result;
}

function viewBounds(model: AdventureModel): Bounds {
  const b = model.bounds;
  if (b && Number.isSafeInteger(b.x) && Number.isSafeInteger(b.y) &&
      Number.isInteger(b.width) && b.width > 0 && b.width <= 128 &&
      Number.isInteger(b.height) && b.height > 0 && b.height <= 128) {
    return { x: b.x - 1, y: b.y - 1, width: b.width + 2, height: b.height + 2 };
  }
  // No layout hints from the server? Use only the disclosed targets, never the atlas.
  const first = model.targets[0] ?? { x: 0, y: 0 };
  let minX = first.x, maxX = first.x, minY = first.y, maxY = first.y;
  for (const { x, y } of model.targets) {
    minX = Math.min(minX, x); maxX = Math.max(maxX, x);
    minY = Math.min(minY, y); maxY = Math.max(maxY, y);
  }
  let x = minX - 2, y = minY - 2;
  if (maxX - minX < 7) x -= Math.floor((7 - (maxX - minX)) / 2);
  if (maxY - minY < 7) y -= Math.floor((7 - (maxY - minY)) / 2);
  return { x, y, width: Math.min(130, Math.max(12, maxX - minX + 5)),
    height: Math.min(130, Math.max(12, maxY - minY + 5)) };
}

function contains(bounds: Bounds, { x, y }: Point) {
  return x >= bounds.x && x < bounds.x + bounds.width && y >= bounds.y && y < bounds.y + bounds.height;
}

function place(node: HTMLElement, bounds: Bounds, { x, y }: Point) {
  node.style.left = `${100 * (x - bounds.x + .5) / bounds.width}%`;
  node.style.top = `${100 * (y - bounds.y + .5) / bounds.height}%`;
}

// Render only the currently cached published tile cells. Unknown cells are
// transparent and leave the dotted map background visible. One path per tile
// category keeps even the worst allowed viewport to a few DOM nodes.
function drawTerrain(svg: SVGSVGElement, bounds: Bounds, regions: Iterable<Region>) {
  svg.setAttribute('viewBox', `0 0 ${bounds.width} ${bounds.height}`);
  const cells = new Uint8Array(bounds.width * bounds.height);
  const keys = ['', 'ground', 'wall', 'tree', 'water', 'path'];
  let checked = 0;
  for (const r of regions) {
    if (++checked > 512) break;
    const minX = Math.max(bounds.x, r.x), maxX = Math.min(bounds.x + bounds.width, r.x + r.width);
    const minY = Math.max(bounds.y, r.y), maxY = Math.min(bounds.y + bounds.height, r.y + r.height);
    if (maxX <= minX || maxY <= minY) continue;
    for (let y = minY; y < maxY; y++) {
      const row = r.tiles[y - r.y];
      if (!row) continue;
      for (let x = minX; x < maxX; x++) {
        const key = keys.indexOf(tileKind[row[x - r.x]]);
        if (key > 0) cells[(y - bounds.y) * bounds.width + x - bounds.x] = key;
      }
    }
  }
  const paths = keys.map((): string[] => []);
  for (let y = 0; y < bounds.height; y++) {
    for (let x = 0; x < bounds.width;) {
      const key = cells[y * bounds.width + x];
      let end = x + 1;
      while (end < bounds.width && cells[y * bounds.width + end] === key) end++;
      if (key) paths[key].push(`M${x} ${y}h${end - x}v1H${x}z`);
      x = end;
    }
  }
  svg.replaceChildren(...paths.flatMap((data, i) => {
    if (!data.length) return [];
    const path = document.createElementNS(SVG, 'path');
    path.setAttribute('class', `adventure-map-${keys[i]}`);
    path.setAttribute('d', data.join(''));
    return [path];
  }));
}

export function mountAdventureMap(options: Options) {
  const dialog = test(element('dialog', 'adventure-map-dialog'), 'adventure-map-dialog');
  dialog.setAttribute('aria-labelledby', 'adventure-map-title');
  const panel = element('div', 'adventure-map-panel');
  const header = element('header', 'adventure-map-header');
  const headCopy = element('div');
  const eyebrow = element('p', 'adventure-map-eyebrow', 'SNĚNÍ / NAVIGACE');
  const title = element('h2', undefined, 'Mapa dobrodružství');
  title.id = 'adventure-map-title';
  const subtitle = element('p', 'adventure-map-subtitle');
  const closeButton = test(button('Zavřít', 'secondary'), 'adventure-map-close');
  closeButton.autofocus = true;
  headCopy.append(eyebrow, title, subtitle);
  header.append(headCopy, closeButton);

  const body = element('div', 'adventure-map-body');
  const figure = element('div', 'adventure-map-figure');
  const mapWrap = element('div', 'adventure-map-wrap');
  const surface = test(element('div', 'adventure-map-surface'), 'adventure-map-surface');
  surface.setAttribute('aria-label', 'Mapa známého okolí a dostupných cílů');
  surface.setAttribute('role', 'group');
  const terrain = document.createElementNS(SVG, 'svg');
  terrain.setAttribute('aria-hidden', 'true');
  terrain.setAttribute('preserveAspectRatio', 'none');
  const markers = element('div', 'adventure-map-markers');
  const player = test(element('span', 'adventure-map-player', '▲'), 'adventure-map-player');
  player.hidden = true;
  player.title = 'Tvoje poloha a směr';
  player.setAttribute('aria-hidden', 'true');
  surface.append(terrain, markers, player);
  mapWrap.append(surface);
  const key = element('p', 'adventure-map-key', '▲ Tvoje poloha · Tečkovaný terén není zmapovaný.');
  const objectives = element('section', 'adventure-map-objectives');
  const listTitle = element('h3', undefined, 'Kam se vydat');
  const list = element('ul', 'adventure-map-targets');
  objectives.append(listTitle, list);
  figure.append(mapWrap, key);
  body.append(figure, objectives);

  const footer = element('footer', 'adventure-map-footer');
  const atlasButton = test(button('Atlas světa', 'secondary'), 'adventure-map-atlas');
  footer.append(atlasButton);
  panel.append(header, body, footer);
  dialog.append(panel);
  document.body.append(dialog);

  let model: AdventureModel | undefined;
  let bounds: Bounds | undefined;
  let lastPosition: Point | undefined;
  let bearing = 0;
  let selected: string | undefined;
  let previousActive: HTMLElement | null = null;
  let signature = '';
  const pickables = new Map<string, HTMLButtonElement[]>();

  function markerPosition() {
    player.hidden = !bounds || !lastPosition || !contains(bounds, lastPosition);
    if (!player.hidden && bounds && lastPosition) {
      place(player, bounds, lastPosition);
      player.style.setProperty('--map-bearing', `${bearing}rad`);
    }
  }

  function showSelection() {
    for (const [id, controls] of pickables) {
      for (const control of controls) control.setAttribute('aria-pressed', String(id === selected));
    }
  }

  function close(restore = true) {
    if (!dialog.open) return;
    if (!restore) previousActive = null;
    dialog.close();
    if (restore) {
      const origin = previousActive;
      previousActive = null;
      if (origin?.isConnected && origin.getClientRects().length > 0) origin.focus({ preventScroll: true });
      else options.focus();
    }
  }

  function refresh() {
    if (!dialog.open || !model || !bounds) return;
    drawTerrain(terrain, bounds, options.regions());
  }

  function pick(id: string) {
    if (!model?.targets.some(target => target.id === id)) return;
    close(false);
    options.choose(id);
    options.focus();
  }

  function addTarget(target: AdventureTarget) {
    const { id, label, icon, kind, status } = target;
    const meta = `${kinds[kind]} · ${states[status]}`;
    const item = element('li');
    const control = test(button('', 'adventure-map-target'), `adventure-map-target-${id}`);
    const symbol = element('span', 'adventure-map-symbol', icon);
    symbol.setAttribute('aria-hidden', 'true');
    const copy = element('span', 'adventure-map-copy');
    copy.append(element('strong', undefined, label), element('small', undefined, meta));
    if (target.detail) copy.append(element('small', undefined, target.detail));
    if (id === model?.recommended) copy.append(element('small', 'adventure-map-suggested', 'Doporučený cíl'));
    control.append(symbol, copy);
    control.dataset.status = status;
    control.addEventListener('click', () => pick(id));
    item.append(control);
    list.append(item);
    const controls = [control];
    if (bounds && contains(bounds, target)) {
      const marker = test(button(icon, 'adventure-map-marker'), `adventure-map-marker-${id}`);
      marker.dataset.status = status;
      marker.title = `${label} (${meta})`;
      marker.setAttribute('aria-label', marker.title);
      marker.addEventListener('click', () => pick(id));
      place(marker, bounds, target);
      markers.append(marker);
      controls.push(marker);
    }
    pickables.set(id, controls);
  }

  function paint() {
    if (!dialog.open || !model) return;
    const next = JSON.stringify(model);
    if (next === signature) return;
    signature = next;
    const activeId = (document.activeElement as HTMLElement | null)?.dataset.testid;
    subtitle.textContent = `${model.title} · ${model.stage} · Svědci ${model.found}/${model.total}`;
    bounds = viewBounds(model);
    surface.style.setProperty('--map-aspect', String(bounds.width / bounds.height));
    list.replaceChildren();
    markers.replaceChildren();
    pickables.clear();
    for (const target of model.targets) addTarget(target);
    if (!model.targets.length) list.append(element('li', undefined, 'Zatím není dostupný žádný cíl.'));
    showSelection();
    markerPosition();
    refresh();
    // Live progress can replace a control while the map is open.
    if (activeId && !dialog.contains(document.activeElement)) {
      const same = [...pickables.values()].flat().find(control => control.dataset.testid === activeId);
      (same ?? closeButton).focus({ preventScroll: true });
    }
  }

  closeButton.addEventListener('click', () => close());
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
  atlasButton.addEventListener('click', () => { close(false); options.openAtlas(); });

  return {
    open() {
      if (!model) return false;
      if (!dialog.open) {
        options.stop();
        previousActive = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        dialog.showModal();
        signature = '';
        paint();
      }
      return true;
    },
    apply(value?: AdventureModel) {
      model = value;
      if (model) paint();
      else close();
    },
    position(value?: Point, direction?: number) {
      lastPosition = value;
      if (direction !== undefined && Number.isFinite(direction)) bearing = direction;
      if (dialog.open) markerPosition();
    },
    selection(id?: string) {
      selected = id;
      if (dialog.open) showSelection();
    },
    refresh,
    close: () => close(),
  };
}
