import './dream-journal.css';
import { dreamSiteIds, type DreamCombatState, type DreamSiteId, type DreamState, type Point } from './protocol';

const siteIcon = { grove:'♣', cave:'◒', chapel:'◇', courtyard:'▦' };
const actorLabel = { ghost:'duch', fairy:'víla', animal:'zvíře' };
const present = <T extends HTMLElement>(id: string) => document.querySelector<T>('[data-testid="' + id + '"]')!;

export type DreamJournalNavigation = {
  choose(id: string): void;
  openMap(): boolean;
  selected(): string | undefined;
};

export function mountDream(send: (message: object) => boolean, stop: () => void, focus: () => void,
                           refreshAction: () => void, nav?: DreamJournalNavigation, useTraining?: () => boolean) {
  const panel = present<HTMLDialogElement>('dream-dialog');
  const opener = present<HTMLButtonElement>('open-dream');
  const proxy = present<HTMLButtonElement>('mode-dream');
  const hints = present('dream-hints');
  const title = present('dream-title');
  const task = present('dream-current-task');
  const suggestions = present('dream-suggestions');
  const nearest = present<HTMLButtonElement>('dream-nav-nearest');
  const scroll = panel.querySelector<HTMLElement>('.dream-journal-scroll')!;
  const navControls = present('dream-nav-controls');
  const mapShortcut = present<HTMLButtonElement>('dream-nav-map');
  const statusText = present('dream-progress');
  const trainingControls = present('dream-training-controls');
  const training = present<HTMLButtonElement>('dream-training');
  const trainingNote = present('dream-training-note');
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
  function choose(id: string) {
    close();
    if (online) focus();
    nav?.choose(id);
  }
  function target(id: string, label: string) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'secondary dream-target';
    button.dataset.testid = 'dream-nav-' + id.replace(':', '-');
    button.dataset.dreamTarget = id;
    button.textContent = label;
    button.setAttribute('aria-pressed', String(nav?.selected() === id));
    button.addEventListener('click', () => choose(id));
    return button;
  }
  function refreshTargets() {
    for (const button of panel.querySelectorAll<HTMLButtonElement>('button[data-dream-target]'))
      button.setAttribute('aria-pressed', String(nav?.selected() === button.dataset.dreamTarget));
  }
  function refreshSuggestion() {
    const position = at;
    const visited = state?.clues;
    const next = position && state?.inside && !state.open && state.sites
      .filter(site => !visited?.some(clue => clue.id === site.id))
      .reduce<(typeof state.sites)[number] | undefined>((best, site) => {
        const distance = (point: Point) => (position.x - point.x) ** 2 + (position.y - point.y) ** 2;
        return !best || distance(site) < distance(best) ? site : best;
      }, undefined);
    nearest.hidden = !nav || !next;
    if (next) {
      nearest.dataset.dreamTarget = 'site:' + next.id;
      nearest.textContent = 'Nejbližší svědek: ' + next.actor.name;
    } else delete nearest.dataset.dreamTarget;
  }
  function open() {
    if (!online || !state || panel.open || document.querySelector('dialog[open]')) return;
    stop();
    refreshSuggestion();
    refreshTargets();
    panel.showModal();
    scroll.scrollTop = 0;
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
    task.textContent = !state.inside ? 'Najdi vstup do dobrodružství.' :
      state.done ? 'Hotovo! Průchod tě vrátí do Gemma Village.' :
      state.open ? 'Dojdi k závěrečnému místu a dokonči příběh.' :
      state.clues.length === 3 ? 'Vrať se k runové bráně a vyřeš hádanku.' :
      'Oslov svědky a získej jejich stopy.';
    suggestions.hidden = !nav;
    if (nav) {
      suggestions.replaceChildren();
      if (!state.inside) suggestions.append(target('entry', 'Najít vstup do snu'));
      else {
        if (!state.open) suggestions.append(target('gate', 'Najít runovou bránu'));
        else if (!state.done) suggestions.append(target('finale', 'Najít závěr příběhu'));
        suggestions.append(target('exit', '⌂ Cesta zpět do Gemma Village'));
      }
    }
    navControls.hidden = !nav;
    if (panel.open) { refreshSuggestion(); refreshTargets(); }
    story.replaceChildren(...state.legend.map(text => {
      const row = document.createElement('p'); row.textContent = text; return row;
    }));
    sites.replaceChildren(...(state.inside ? state.sites.map(site => {
      const row = document.createElement('li');
      const name = document.createElement('strong');
      const visited = state?.clues.some(clue => clue.id === site.id);
      name.textContent = siteIcon[site.kind] + ' ' + site.actor.name;
      const place = document.createElement('span');
      place.className = 'dream-site-place';
      place.textContent = actorLabel[site.actor.kind] + ' · ' + site.name + ' · ' + coords(site);
      const badge = document.createElement('span');
      badge.className = visited ? 'dream-site-visited' : 'dream-site-missing';
      badge.textContent = visited ? '✓ Navštíveno' : '○ Dosud nenalezeno';
      const detail = document.createElement('div');
      detail.append(name, place, badge);
      row.append(detail);
      if (nav) row.append(target('site:' + site.id, 'Navigovat: ' + site.actor.name));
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
  panel.addEventListener('close', () => {
    if (online && !document.querySelector('dialog[open]')) focus();
  });
  nearest.addEventListener('click', () => {
    if (!nearest.hidden && nearest.dataset.dreamTarget) choose(nearest.dataset.dreamTarget);
  });
  mapShortcut.addEventListener('click', () => {
    if (!nav || !panel.open) return;
    close();
    if (!nav.openMap() && online) focus();
  });
  training.addEventListener('click', () => { if (!trainingControls.hidden && useTraining?.()) close(); });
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
    training(next?: DreamCombatState['training']) {
      trainingControls.hidden = !next;
      if (!next) return;
      const active=next==='active';
      const label=active?'Ukončit trénink':next==='complete'?'Znovu bojovat':'Tréninková aréna';
      const note=active?'Tento pokus je dočasný. Relikvii i příběh už máš uložené.':
        'Soukromý trénink proti deseti strážcům. Bez nové odměny a bez změn příběhu.';
      if (training.textContent!==label) training.textContent=label;
      if (trainingNote.textContent!==note) trainingNote.textContent=note;
    },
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
