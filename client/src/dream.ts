import { dreamSiteIds, type DreamSiteId, type DreamState, type Point } from './protocol';

const siteIcon = { grove:'♣', cave:'◒', chapel:'◇', courtyard:'▦' };
const actorLabel = { ghost:'duch', fairy:'víla', animal:'zvíře' };
const present = <T extends HTMLElement>(id: string) => document.querySelector<T>('[data-testid="' + id + '"]')!;

export function mountDream(send: (message: object) => boolean, stop: () => void, focus: () => void,
                           refreshAction: () => void) {
  const panel = present<HTMLDialogElement>('dream-dialog');
  const opener = present<HTMLButtonElement>('open-dream');
  const proxy = present<HTMLButtonElement>('mode-dream');
  const hints = present('dream-hints');
  const title = present('dream-title');
  const statusText = present('dream-progress');
  const story = document.querySelector<HTMLElement>('#dream-legend')!;
  const sites = present<HTMLUListElement>('dream-sites');
  const clues = present<HTMLUListElement>('dream-clues');
  const message = present('dream-message');
  const primary = present<HTMLButtonElement>('dream-primary');
  const leave = present<HTMLButtonElement>('dream-return');
  const options = document.querySelector<HTMLFieldSetElement>('#dream-runes')!;
  const symbols = document.querySelector<HTMLElement>('#dream-symbols')!;
  const sequenceText = present('dream-sequence');
  const clear = present<HTMLButtonElement>('dream-clear');
  const solve = present<HTMLButtonElement>('dream-solve');
  const choices = new Map<DreamSiteId, HTMLButtonElement>();
  const sequence: DreamSiteId[] = [];
  let at: Point | undefined, state: DreamState | undefined, online = false;
  function near(p: Point) { return !!at && Math.abs(at.x-p.x) + Math.abs(at.y-p.y) <= 1; }
  function coords(p: Point) { return 'X ' + p.x + ' / Y ' + p.y; }
  function close() { if (panel.open) panel.close(); }
  function open() {
    if (!online || !state || panel.open || document.querySelector('dialog[open]')) return;
    stop();
    panel.showModal();
  }
  function primaryAction() {
    if (!state || !online) return;
    if (!state.inside) return near(state.portal) ? {
      label: 'Vstoupit do snu',
      action: {type:'dream_enter'},
      close: true,
    } : undefined;
    if (state.open && !state.done && near(state.finale)) return {
      label: 'Dokončit příběh', action: {type:'dream_finish'},
    };
    const site = state.sites.find(s => near(s));
    if (site) return { label: 'Oslovit: ' + site.actor.name, action: {type:'dream_inspect',site:site.id} };
    return undefined;
  }
  function feedback(text: string | undefined) {
    message.hidden = !text;
    if (message.textContent !== (text ?? '')) message.textContent = text ?? '';
  }
  function renderSequence() {
    for (const [id, button] of choices) button.disabled = !state?.clues.some(s => s.id === id) || sequence.includes(id);
    clear.disabled = sequence.length === 0;
    solve.disabled = sequence.length !== 3;
    sequenceText.textContent = sequence.length
      ? sequence.map(id => state?.clues.find(clue => clue.id === id)?.rune).join(' → ')
      : 'Pořadí zatím nevybráno.';
  }
  function renderLocal() {
    const action = primaryAction();
    primary.hidden = !action;
    if (action && primary.textContent !== action.label) primary.textContent = action.label;
    leave.hidden = !(online && state?.inside && near(state.exit));
    options.hidden = !(online && state?.inside && !state.open && state.clues.length === 3 && near(state.door));
  }
  function renderState() {
    opener.hidden = proxy.hidden = !online || !state;
    hints.hidden = !online || !state?.inside;
    if (!state || !online) { close(); return; }
    title.textContent = state.title;
    if (!state.inside) statusText.textContent = 'Vstup do snu najdeš u cedule · ' + coords(state.portal);
    else if (state.done) statusText.textContent = 'Příběh dokončen. Návrat · ' + coords(state.exit);
    else if (state.open) statusText.textContent = 'Brána je otevřená. Závěr příběhu · ' + coords(state.finale);
    else statusText.textContent = 'Známé runy: ' + state.clues.length + '/3. ' + state.door.name + ' · ' + coords(state.door);
    story.replaceChildren(...state.legend.map(text => {
      const row = document.createElement('p'); row.textContent = text; return row;
    }));
    sites.replaceChildren(...(state.inside ? state.sites.map(site => {
      const row = document.createElement('li');
      row.textContent = siteIcon[site.kind] + ' ' + site.name + ' · ' + site.actor.name +
        ' (' + actorLabel[site.actor.kind] + ') · ' + coords(site);
      return row;
    }) : []));
    clues.replaceChildren(...state.clues.map(clue => {
      const row = document.createElement('li');
      const rune = document.createElement('strong'); rune.textContent = clue.rune + ': ';
      row.append(rune, document.createTextNode(clue.line));
      return row;
    }));
    feedback(state.message);
    for (const [id, button] of choices) button.textContent = state.clues.find(s => s.id === id)?.rune ?? 'Neznámá runa';
    renderSequence();
    renderLocal();
  }
  for (const id of dreamSiteIds) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'secondary'; button.dataset.testid = 'dream-symbol-' + id;
    button.addEventListener('click', () => {
      if (!button.disabled && sequence.length < 3) { sequence.push(id); renderSequence(); }
    });
    choices.set(id, button); symbols.append(button);
  }
  clear.addEventListener('click', () => { sequence.length = 0; renderSequence(); });
  solve.addEventListener('click', () => {
    if (options.hidden || solve.disabled || sequence.length !== 3) return;
    if (send({type:'dream_solve', runes: [...sequence]})) {
      sequence.length = 0; renderSequence();
    }
  });
  opener.addEventListener('click', open);
  present('dream-close').addEventListener('click', close);
  panel.addEventListener('close', () => { if (online) focus(); });
  primary.addEventListener('click', () => {
    const action = primaryAction();
    if (action && send(action.action) && action.close) close();
  });
  leave.addEventListener('click', () => {
    if (online && state?.inside && near(state.exit) && send({type:'dream_leave'})) close();
  });
  for (const [name,text] of [['dream-hint','/napoveda'], ['dream-hint-more','/napoveda dal'],
                           ['dream-hint-solve','/napoveda reseni']]) {
    present(name).addEventListener('click', () => { if (online && state?.inside) send({type:'chat', text}); });
  }

  return {
    apply(next?: DreamState) {
      if (state?.inside !== next?.inside || state?.open !== next?.open) sequence.length = 0;
      state = next;
      renderState(); refreshAction();
    },
    position(p?: Point) {
      if (p?.x === at?.x && p?.y === at?.y) return;
      at = p; renderLocal();
    },
    status(active: boolean) { online = active; renderState(); },
    nearby(outside = true) {
      if (!state || !online || (!outside && !state.inside)) return;
      const action = primaryAction();
      if (action) return { label: action.label, run: open };
      if (state.inside && !state.open && near(state.door)) return { label:'Runová brána', run:open };
      if (state.inside && near(state.exit)) return { label:'Návrat', run:open };
    },
    error(text: string) { feedback(text); return panel.open; },
    location() { return state?.inside ? state.title : undefined; },
  };
}
