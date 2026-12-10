import type { BuildingInspection, BuildingKind, Civilization, ObjectKind, Point } from './protocol';

const names: Record<ObjectKind, [string, string]> = {
  snow_bloom: ['Sněžný květ', 'Jemný květ ze sněžného kraje.'],
  river_stone: ['Říční oblázek', 'Hladký kámen obroušený vodou.'],
  sun_seed: ['Sluneční semínko', 'Drobné semínko z teplejšího kraje.'],
};

const buildingNames: Record<BuildingKind, string> = {
  house: 'Dům', well: 'Studna', market: 'Tržiště', ruins: 'Ruiny',
};

function requestId() {
  // UUID v4 works even in an isolated RFC1918 HTTP browser where
  // crypto.randomUUID is unavailable. Never substitute Math.random.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = [...bytes].map(x => x.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0,8), hex.slice(8,12), hex.slice(12,16), hex.slice(16,20), hex.slice(20)].join('-');
}

export function mountCivilization(send: (message: object) => boolean) {
  const panel = document.querySelector<HTMLDetailsElement>('[data-testid=civilization-panel]')!;
  const title = document.querySelector<HTMLElement>('[data-testid=civilization-title]')!;
  const place = document.querySelector<HTMLElement>('[data-testid=civilization-place]')!;
  const objects = document.querySelector<HTMLElement>('[data-testid=civilization-objects]')!;
  const inventory = document.querySelector<HTMLElement>('[data-testid=civilization-inventory]')!;
  const feedback = document.querySelector<HTMLElement>('[data-testid=civilization-feedback]')!;
  const buildingSection = document.querySelector<HTMLElement>('[data-testid=civilization-buildings]')!;
  const buildings = document.querySelector<HTMLElement>('[data-testid=civilization-building-list]')!;
  const buildingDetail = document.querySelector<HTMLElement>('[data-testid=civilization-building-detail]')!;
  let selectedBuilding: string | undefined;
  let latest: Civilization | undefined, me: Point | undefined, signedIn = false;
  let pending: string | undefined, timeout = 0, signature = '';
  const near = (pos: Point) => !!me && Math.abs(me.x-pos.x) + Math.abs(me.y-pos.y) <= 1;
  const hint = (text: string) => { if (feedback.textContent !== text) feedback.textContent = text; };

  function setPending(value?: string) {
    window.clearTimeout(timeout);
    pending = value;
    if (pending) timeout = window.setTimeout(() => {
      pending = undefined;
      hint('Odpověď nedorazila. Stav znovu ověř pohybem ve hře.');
      render();
    }, 5000);
  }

  function submit(message: object) {
    if (!signedIn || pending) return;
    const id = requestId();
    if (!send({ ...message, request_id: id })) {
      hint('Spojení teď není dostupné.');
      return;
    }
    hint('Čekám na potvrzení…');
    setPending(id);
    render();
  }

  function makeRow(parent: HTMLElement, key: string, label: string, description: string,
                   action: string, allowed: boolean, run: () => void, publicAction = false) {
    const item = document.createElement('li');
    const words = document.createElement('div');
    const name = document.createElement('strong');
    const reason = document.createElement('small');
    name.textContent = label;
    reason.textContent = description;
    words.append(name, reason);
    item.append(words);
    if (signedIn || publicAction) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary';
      button.textContent = action;
      button.dataset.itemAction = key;
      button.setAttribute('aria-label', action + ': ' + label);
      button.disabled = (!publicAction && !!pending) || !allowed;
      button.addEventListener('click', run);
      item.append(button);
    }
    parent.append(item);
  }

  function empty(list: HTMLElement, text: string) {
    const row = document.createElement('li');
    row.className = 'civilization-empty';
    row.textContent = text;
    list.append(row);
  }

  function render() {
    panel.hidden = !latest;
    if (!latest) return;
    const visible = latest.objects.map(obj => ({ obj, ready: near(obj) }));
    const structures = (latest.settlement?.buildings ?? []).filter(b => b.id !== undefined);
    const nearby = structures.map(near);
    if (selectedBuilding && !structures.some((b, i) => b.id === selectedBuilding && nearby[i])) {
      selectedBuilding = undefined;
      buildingDetail.textContent = '';
    }
    const current = JSON.stringify([latest, visible.map(x => x.ready), nearby, signedIn, pending]);
    if (current === signature) return;
    signature = current;
    const focused = document.activeElement instanceof HTMLElement ? document.activeElement.dataset.itemAction : undefined;
    title.textContent = latest.settlement ? latest.settlement.name + ' · Předměty' : 'Předměty a inventář';
    place.textContent = !signedIn ? 'Jako host si můžeš předměty prohlížet, sbírat je mohou přihlášení hráči.'
      : latest.settlement ? 'Pro sběr stůj na stejném nebo sousedním poli.'
      : 'Předmět můžeš položit pouze v osadě.';
    objects.replaceChildren();
    inventory.replaceChildren();
    if (!visible.length) empty(objects, 'Žádný předmět v okolí.');
    for (const {obj, ready} of visible) {
      const [name, description] = names[obj.kind];
      makeRow(objects, obj.id, name, description + ` X ${obj.x} / Y ${obj.y}.`, 'Sebrat', ready,
        () => submit({ type: 'civilization_pickup', object_id: obj.id }));
    }
    if (!latest.inventory.length) empty(inventory, 'Inventář je prázdný.');
    for (const item of latest.inventory) {
      const [name, description] = names[item.kind];
      makeRow(inventory, item.kind, `${name} ×${item.count}`, description, 'Položit', !!latest.settlement,
        () => submit({ type: 'civilization_drop', kind: item.kind }));
    }
    buildingSection.hidden = !structures.length;
    buildings.replaceChildren();
    for (const [index, b] of structures.entries()) {
      if (!b.id) continue;
      const id = b.id;
      const ready = nearby[index];
      const hint = `X ${b.x} / Y ${b.y}.` + (ready ? '' : ' Přistup blíž.');
      makeRow(buildings, id, buildingNames[b.kind], hint, 'Prohlédnout', ready, () => {
        if (!near(b)) return;
        const sent = send({ type: 'civilization_inspect', building_id: id });
        selectedBuilding = sent ? id : undefined;
        buildingDetail.textContent = sent ? 'Prohlížím stavbu…' : 'Spojení teď není dostupné.';
      }, true);
    }
    if (focused && document.activeElement === document.body) {
      const replacement = [...panel.querySelectorAll<HTMLButtonElement>('[data-item-action]')]
        .find(button => button.dataset.itemAction === focused && !button.disabled);
      replacement?.focus({ preventScroll: true });
    }
  }

  return {
    apply(value: Civilization) {
      latest = value;
      if (pending && value.request_id === pending) { setPending(); hint(''); }
      render();
    },
    setPlayer(player: Point | undefined, authenticated: boolean) {
      me = player; signedIn = authenticated; render();
    },
    showBuilding(value: BuildingInspection) {
      if (latest?.region !== value.region || value.building_id !== selectedBuilding) return;
      buildingDetail.textContent = `${value.label}: ${value.text}`;
    },
    buildingError(message: string) { if (selectedBuilding) buildingDetail.textContent = message; },
    reject(message: string) { setPending(); hint(message); render(); },
    reset() {
      latest = undefined; selectedBuilding = undefined; buildingDetail.textContent = '';
      setPending(); signature = ''; hint(''); render();
    },
  };
}
