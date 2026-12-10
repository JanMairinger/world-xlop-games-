type Page = 'dialogue' | 'memory' | 'lore' | 'chronicle';
type Outcome = 'timeout' | 'offline';
type ChronicleEntry = { id: string; actor_name: string; kind: string; place: string | null; created_at: string };
const chronicledActions: Record<string, string> = {
  visit: 'navštívila místo', goal_completed: 'dokončila cíl', rest: 'začala odpočívat', legend: 'zapsala neověřený návrh legendy', construction: 'postavila stavbu',
};
type Role = 'human' | 'ai';
type ActorRole = 'companion' | 'director' | 'mayor';
type Actor = { id: string; name: string; role: ActorRole; ready: boolean; owned: boolean };
type Settings = { share: boolean; remember: boolean; canReview: boolean; civilizationIdeas?: boolean };
type Message = { id: string; role: Role; text: string; at: string; actorId?: string };
type Category = 'rumour' | 'legend' | 'dream' | 'event';
type Lore = {
  id: string; actorId: string; actorName: string; category: Category; title: string; text: string;
  status: 'pending' | 'approved' | 'rejected'; at: string; reactions: number;
  source?: 'autonomous' | 'requested';
  civilization?: { regionId: string; kind: 'settlement' | 'object' };
};
const categories: Record<Category, string> = {
  rumour: 'Fáma', legend: 'Legenda', dream: 'Sen', event: 'Návrh události',
};
const statuses: Record<Lore['status'], string> = {
  pending: 'Neověřený návrh', approved: 'Schválená fikce', rejected: 'Zamítnutý návrh',
};
const roles: Record<ActorRole, string> = {
  companion: 'společník', director: 'tvůrce světa', mayor: 'živá starostka',
};

class RequestError extends Error {
  constructor(readonly status: number, readonly code?: string) { super('Požadavek se nezdařil.'); }
}
async function request<T>(path: string, method = 'GET', body?: object): Promise<T> {
  const res = await fetch('/api/v1/' + (path === 'chronicle' ? path : 'imagination/' + path), {
    method, cache: 'no-store', credentials: 'same-origin',
    headers: body === undefined ? { Accept: 'application/json' } :
      { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(6000),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => undefined);
    throw new RequestError(res.status, typeof body?.detail === 'string' ? body.detail : undefined);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}
function errorText(error: unknown) {
  if (error instanceof RequestError) {
    if (error.status === 401) return 'Přihlášení vypršelo. Otevři Profil a přihlas se.';
    if (error.status === 403) return 'Chybí souhlas nebo oprávnění k této akci.';
    if (error.status === 404) return 'Tato postava, záznam nebo funkce už nejsou dostupné.';
    if (error.code === 'actor_not_ready') return 'Tato AI je offline.';
    if (error.code === 'civilization_bridge_required') return 'Pro návrhy osad a předmětů aktualizuj AI Bridge a znovu ho připoj.';
    if (error.code === 'civilization_settlement_required') return 'Nejdřív dojdi se svou postavou do kraje s osadou v novém pomezí.';
    if (error.code === 'duplicate_address') return 'Stejnou otázku už AI dostala. Počkej chvíli nebo ji napiš jinak.';
    if (error.status === 409) return 'AI ještě odpovídá, není dostupná nebo se záznam už změnil. Zkus obnovit.';
    if (error.status === 422) return 'Zkontroluj text a vybranou postavu.';
    if (error.status === 429) return 'Teď je příliš mnoho požadavků. Počkej chvíli a zkus to znovu.';
  }
  return 'Nepodařilo se spojit s pamětí tohoto světa. Zkus to znovu.';
}
function stamp(at: string) {
  const el = document.createElement('time');
  const date = new Date(at);
  if (Number.isFinite(date.getTime())) {
    el.dateTime = date.toISOString();
    el.textContent = date.toLocaleString('cs-CZ', { dateStyle: 'short', timeStyle: 'short' });
  }
  return el;
}

export function mountImagination(stopMoving: () => void) {
  const $ = <T extends HTMLElement = HTMLElement>(key: string) =>
    document.querySelector<T>('[data-testid="' + key + '"]')!;
  const button = (key: string) => $<HTMLButtonElement>(key);
  const select = (key: string) => $<HTMLSelectElement>(key);
  const control = (key: string) => $<HTMLInputElement>(key);
  const sections: Page[] = ['dialogue', 'memory', 'lore', 'chronicle'];
  const modal = $<HTMLDialogElement>('imagination-dialog');
  const feedback = document.querySelector('#imagination-feedback')!;
  const message = $<HTMLTextAreaElement>('dialogue-text');
  const log = $('dialogue-log');
  const option = (text: string, value: string) => {
    const item = document.createElement('option');
    item.value = value;
    item.textContent = text;
    return item;
  };
  let page: Page = 'dialogue', settings: Settings | undefined, actors: Actor[] = [];
  let generation = 0, pending = false, writing = false, refreshing = false, loading = false, timer = 0;
  let hasMemory = false;
  let requestedActor = '', requestedRole: ActorRole | undefined;
  let shownMessages = '';
  let lastDialogueRead = -Infinity;
  let outcome: Outcome | undefined;

  function note(text = '') { feedback.textContent = text; }
  function valid(g: number) { return modal.open && generation === g; }
  function fillActors(input: HTMLSelectElement, available: Actor[], desired: string, placeholder: string) {
    const items = available.map(a => {
      const entry = option('AI · ' + a.name + ' (' + roles[a.role] + (a.ready ? ')' : ', offline)'), a.id);
      entry.disabled = !a.ready;
      return entry;
    });
    input.replaceChildren(option(placeholder, ''), ...items);
    if (available.some(a => a.id === desired)) input.value = desired;
  }
  function updateForm() {
    const target = actors.find(a => a.id === select('dialogue-actor').value);
    const canSpeak = !!settings?.share && !!target?.ready && !pending && !writing && !loading;
    select('dialogue-actor').disabled = loading || writing;
    button('open-ai-settings').hidden = !!settings?.share;
    message.disabled = !canSpeak;
    button('dialogue-send').disabled = !canSpeak;
    const isIdea = ['settlement_idea', 'object_idea'].includes(select('lore-topic').value);
    if (isIdea) select('lore-category').value = 'dream';
    select('lore-category').disabled = isIdea || writing;
    $('civilization-idea-hint').hidden = !isIdea;
    button('lore-request').disabled = writing || !actors.some(a => a.ready && a.id === select('lore-actor').value);
    button('memory-save').disabled = writing || !settings;
    button('memory-delete').disabled = writing || !settings || !hasMemory;
    button('memory-delete-confirm').disabled = writing || !settings;
    $('dialogue-availability').textContent = settings?.share ?
      (pending ? 'AI zpracovává tvoji zprávu…' :
       outcome === 'timeout' ? 'AI neodpověděla včas. Můžeš jí napsat znovu.' :
       outcome === 'offline' || (target && !target.ready) ? 'Tato AI je offline.' :
       !target ? 'Vyber postavu s připojeným Bridge pro přímé rozhovory.' : 'Na oslovení odpoví pouze vybraná AI.') :
      'Nejdřív povol sdílení vlastních přímých zpráv v Soukromé paměti.';
    control('memory-remember').disabled = !control('dialogue-sharing').checked || writing;
  }
  function presentSettings() {
    for (const id of ['dialogue-controls', 'memory-controls', 'worldbook-create']) $(id).hidden = !settings;
    for (const id of ['dialogue-guest', 'memory-guest', 'worldbook-guest']) $(id).hidden = !!settings;
    const topics = select('lore-topic');
    const supportsIdeas = settings?.civilizationIdeas === true;
    if (!supportsIdeas && ['settlement_idea', 'object_idea'].includes(topics.value)) topics.value = 'village';
    for (const choice of topics.querySelectorAll<HTMLOptionElement>('[data-civilization-idea]')) {
      choice.hidden = choice.disabled = !supportsIdeas;
    }
    control('dialogue-sharing').checked = settings?.share ?? false;
    control('memory-remember').checked = settings?.remember ?? false;
    updateForm();
  }
  function presentActors() {
    const dial = select('dialogue-actor'), lore = select('lore-actor');
    const requested = requestedActor || actors.find(a => a.role === requestedRole && a.ready)?.id ||
      (!requestedRole ? dial.value : '');
    if (requestedRole && !requested) note('Živá starostka není připojená. Předem napsaná Gemma je stále na mapě.');
    else if (requestedActor && !actors.some(a => a.id === requestedActor && a.ready)) {
      note('Tato postava není pro přímé oslovení dostupná.');
    }
    fillActors(dial, actors, requested, 'Vyber postavu k oslovení');
    fillActors(lore, actors.filter(a => a.owned || a.role === 'director'), lore.value, 'Vyber vlastní AI nebo tvůrce světa');
    requestedActor = '';
    requestedRole = undefined;
    updateForm();
  }
  function makeMessage(entry: Message, memory = false) {
    const row = document.createElement('p');
    row.className = 'imagination-message';
    row.dataset.role = entry.role;
    row.dataset.testid = memory ? 'memory-entry' : 'dialogue-message';
    const name = document.createElement('strong');
    const actor = actors.find(a => a.id === entry.actorId);
    name.textContent = (entry.role === 'ai' ? 'AI' + (actor ? ' · ' + actor.name : '') : 'Ty') + ': ';
    row.append(name, document.createTextNode(entry.text), stamp(entry.at));
    return row;
  }
  async function loadDialogue(g: number, actorId: string, quiet: boolean) {
    if (!settings?.share || !actorId || !valid(g)) return;
    lastDialogueRead = performance.now();
    try {
      const data = await request<{ messages: Message[]; pending: boolean; outcome?: Outcome }>(
        'dialogue?actorId=' + encodeURIComponent(actorId),
      );
      if (!valid(g) || select('dialogue-actor').value !== actorId || page !== 'dialogue') return;
      pending = data.pending;
      outcome = data.outcome;
      const signature = JSON.stringify(data.messages);
      if (shownMessages !== signature) {
        shownMessages = signature;
        log.replaceChildren(...data.messages.map(entry => makeMessage(entry)));
        if (!data.messages.length) log.textContent = 'Tento rozhovor ještě nezačal.';
        log.scrollTop = log.scrollHeight;
      }
      updateForm();
    } catch (error) {
      if (!valid(g) || page !== 'dialogue' || select('dialogue-actor').value !== actorId) return;
      if (error instanceof RequestError && (error.status === 401 || error.status === 403)) {
        log.replaceChildren();
        pending = false;
        outcome = undefined;
        settings = undefined;
        presentSettings();
        note(errorText(error));
      } else if (!quiet) {
        pending = false;
        updateForm();
        note(errorText(error));
      }
    }
  }
  async function loadMemory(g: number) {
    if (!settings || !valid(g)) return;
    const data = await request<{ entries: Message[] }>('memory');
    if (!valid(g) || page !== 'memory') return;
    const area = $('memory-log');
    area.replaceChildren(...data.entries.map(entry => makeMessage(entry, true)));
    if (!data.entries.length) area.textContent = 'Zatím žádné uložené vzpomínky.';
    hasMemory = data.entries.length > 0;
    updateForm();
  }
  function card(entry: Lore) {
    const item = document.createElement('article');
    item.className = 'imagination-card';
    item.dataset.testid = 'worldbook-entry';
    item.dataset.status = entry.status;
    item.dataset.loreId = entry.id;
    const meta = document.createElement('div'), label = document.createElement('span');
    const byline = document.createElement('span'), title = document.createElement('h4'), text = document.createElement('p');
    meta.className = 'worldbook-meta';
    label.className = 'worldbook-badge';
    label.textContent = statuses[entry.status] ?? 'Neověřený návrh';
    byline.className = 'worldbook-ai';
    byline.textContent = 'AI · ' + (entry.actorName || 'Společník');
    const concept = entry.civilization?.kind === 'settlement' ? 'Nápad na osadu'
      : entry.civilization?.kind === 'object' ? 'Nápad na předmět' : null;
    meta.append(label, document.createTextNode(concept ?? categories[entry.category] ?? 'Fikce'), byline);
    if (entry.source === 'autonomous') {
      const source = document.createElement('span');
      source.textContent = 'Z vlastní iniciativy';
      meta.append(source);
    }
    meta.append(stamp(entry.at));
    title.textContent = entry.title;
    text.className = 'worldbook-text';
    text.textContent = entry.text;
    item.append(meta, title, text);
    if (concept) {
      const note = document.createElement('p');
      note.className = 'profile-note';
      note.textContent = 'Fikce. Ani schválení nemění mapu nebo inventář.';
      item.append(note);
    }
    const footer = document.createElement('div');
    footer.className = 'profile-buttons';
    function action(text: string, id: string, operation: () => Promise<unknown>) {
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'secondary';
      action.dataset.testid = id;
      action.textContent = text;
      action.addEventListener('click', () => void run(async g => {
        await operation();
        await loadLore(g);
      }));
      footer.append(action);
    }
    if (settings?.canReview && entry.status === 'pending') {
      action('Schválit jako fikci', 'lore-approve', () =>
        request('lore/' + encodeURIComponent(entry.id) + '/review', 'POST', { decision: 'approved' }));
      action('Zamítnout', 'lore-reject', () =>
        request('lore/' + encodeURIComponent(entry.id) + '/review', 'POST', { decision: 'rejected' }));
    }
    if (settings && entry.status !== 'rejected') {
      action('Zajímavé · ' + entry.reactions, 'lore-react', () =>
        request('lore/' + encodeURIComponent(entry.id) + '/react', 'POST', {}));
    }
    if (footer.childElementCount) item.append(footer);
    return item;
  }
  async function loadLore(g: number) {
    const data = await request<{ entries: Lore[] }>('lore');
    if (!valid(g) || page !== 'lore') return;
    const list = $('worldbook-list');
    list.replaceChildren(...data.entries.map(card));
    if (!data.entries.length) list.textContent = 'Kniha je zatím prázdná. Na první příběh teprve čeká.';
  }
  async function loadChronicle(g: number) {
    const data = await request<{ entries: ChronicleEntry[] }>('chronicle');
    if (!valid(g) || page !== 'chronicle') return;
    const list = $('chronicle-list');
    const entries = data.entries.slice(0, 100).flatMap(entry => {
      if (!Object.hasOwn(chronicledActions, entry.kind)) return [];
      const row = document.createElement('li');
      row.className = 'imagination-card';
      row.dataset.testid = 'chronicle-entry';
      const name = document.createElement('strong');
      name.textContent = 'AI · ' + entry.actor_name;
      const place = entry.place ? ': ' + entry.place : '';
      row.append(name, document.createTextNode(' ' + chronicledActions[entry.kind] + place + '.'), stamp(entry.created_at));
      return [row];
    });
    if (entries.length) list.replaceChildren(...entries);
    else {
      const row = document.createElement('li');
      row.textContent = 'Svět zatím nemá zaznamenané činnosti AI.';
      list.replaceChildren(row);
    }
  }
  async function run(work: (g: number) => Promise<void>) {
    if (writing || !modal.open) return;
    const g = generation;
    writing = true;
    note();
    updateForm();
    try { await work(g); }
    catch (error) { if (valid(g)) note(errorText(error)); }
    finally { if (valid(g)) { writing = false; updateForm(); } }
  }
  async function begin(next: Page, actorId = '', actorRole?: ActorRole) {
    if (modal.open && writing) return;
    if (!modal.open) {
      if (document.querySelector('dialog[open]')) return;
      stopMoving();
      modal.showModal();
    }
    const g = ++generation;
    loading = true;
    page = next;
    pending = refreshing = false;
    outcome = undefined;
    hasMemory = false;
    requestedActor = actorId;
    requestedRole = actorRole;
    log.replaceChildren();
    $('memory-log').replaceChildren();
    $('memory-confirm').hidden = true;
    shownMessages = '';
    message.value = '';
    note();
    updateForm();
    for (const id of sections) {
      document.querySelector<HTMLElement>('#imagination-' + id)!.hidden = next !== id;
      if (id === next) button('imagination-tab-' + id).setAttribute('aria-current', 'true');
      else button('imagination-tab-' + id).removeAttribute('aria-current');
    }
    try {
      if (!settings) {
        const state = await request<Settings>('state').catch(error => {
          if (error instanceof RequestError && [401, 403, 404].includes(error.status)) return undefined;
          throw error;
        });
        if (!valid(g)) return;
        settings = state;
      }
      presentSettings();
      if (settings) {
        const data = await request<{ actors: Actor[] }>('targets');
        if (!valid(g)) return;
        actors = data.actors;
        presentActors();
      }
      if (next === 'chronicle') await loadChronicle(g);
      else if (next === 'lore') await loadLore(g);
      else if (next === 'memory') await loadMemory(g);
      else await loadDialogue(g, select('dialogue-actor').value, false);
    } catch (error) { if (valid(g)) note(errorText(error)); }
    finally { if (valid(g)) { loading = false; updateForm(); } }
  }
  for (const name of sections) button('imagination-tab-' + name).addEventListener('click', () => open(name));
  button('open-ai-settings').addEventListener('click', () => open('memory'));
  button('open-ai-dialogue').addEventListener('click', () => open('dialogue'));
  button('open-worldbook').addEventListener('click', () => open('lore'));
  button('chronicle-refresh').addEventListener('click', () => void run(loadChronicle));
  button('worldbook-refresh').addEventListener('click', () => void run(async g => {
    if (settings) {
      const data = await request<{ actors: Actor[] }>('targets');
      if (valid(g)) { actors = data.actors; presentActors(); }
    }
    await loadLore(g);
  }));
  select('dialogue-actor').addEventListener('change', () => {
    pending = false;
    outcome = undefined;
    shownMessages = '';
    message.value = '';
    log.replaceChildren();
    note();
    updateForm();
    void loadDialogue(generation, select('dialogue-actor').value, false);
  });
  select('lore-actor').addEventListener('change', updateForm);
  control('dialogue-sharing').addEventListener('change', () => {
    if (!control('dialogue-sharing').checked) control('memory-remember').checked = false;
    updateForm();
  });
  document.querySelector('#dialogue-form')!.addEventListener('submit', event => {
    event.preventDefault();
    const text = message.value.normalize('NFC').trim(), actorId = select('dialogue-actor').value;
    if (!settings?.share || button('dialogue-send').disabled) return;
    if (!text || [...text].length > 140 || /\p{C}/u.test(text)) {
      note('Použij nejvýš 140 znaků a žádné řídicí znaky.'); return;
    }
    void run(async g => {
      await request('dialogue', 'POST', { actorId, text });
      if (!valid(g)) return;
      if (select('dialogue-actor').value === actorId) {
        message.value = '';
        pending = true;
        outcome = undefined;
        updateForm();
        await loadDialogue(g, actorId, false);
      }
    });
  });
  document.querySelector('#memory-settings')!.addEventListener('submit', event => {
    event.preventDefault();
    const share = control('dialogue-sharing').checked, remember = share && control('memory-remember').checked;
    void run(async g => {
      const next = await request<Settings>('state', 'PATCH', { share, remember });
      if (!valid(g)) return;
      settings = next;
      presentSettings();
      await loadMemory(g);
      if (valid(g)) note('Nastavení souhlasu je uložené.');
    });
  });
  button('memory-delete').addEventListener('click', () => {
    $('memory-confirm').hidden = false;
    button('memory-delete-confirm').focus();
  });
  button('memory-delete-cancel').addEventListener('click', () => {
    $('memory-confirm').hidden = true;
    button('memory-delete').focus();
  });
  button('memory-delete-confirm').addEventListener('click', () => void run(async g => {
    await request('memory', 'DELETE');
    if (!valid(g)) return;
    $('memory-confirm').hidden = true;
    await loadMemory(g);
    if (valid(g)) note('Paměť tohoto světa byla smazána.');
  }));
  select('lore-topic').addEventListener('change', updateForm);
  document.querySelector('#worldbook-form')!.addEventListener('submit', event => {
    event.preventDefault();
    if (button('lore-request').disabled) return;
    const args = { actorId: select('lore-actor').value, category: select('lore-category').value, topic: select('lore-topic').value };
    void run(async g => {
      await request('lore', 'POST', args);
      if (valid(g)) note('AI dostala žádost. Návrh se objeví v Knize světa až po dokončení.');
      await loadLore(g);
    });
  });
  modal.addEventListener('close', () => {
    // Drop private render state when leaving the overlay. Requests cannot repaint a closed or reopened dialog.
    ++generation;
    settings = undefined;
    actors = [];
    pending = writing = refreshing = loading = hasMemory = false;
    shownMessages = '';
    log.replaceChildren();
    $('memory-log').replaceChildren();
    $('worldbook-list').replaceChildren();
    $('chronicle-list').replaceChildren();
    outcome = undefined;
    select('dialogue-actor').replaceChildren();
    select('lore-actor').replaceChildren();
    message.value = '';
    note();
    presentSettings();
    window.clearInterval(timer);
    timer = 0;
  });
  function open(next: Page, id = '', role?: ActorRole) {
    void begin(next, id, role);
    if (modal.open && !timer) timer = window.setInterval(() => {
      if (page !== 'dialogue' || loading || refreshing || writing || !modal.open || document.hidden) return;
      if (!pending && performance.now() - lastDialogueRead < 15000) return;
      const g = generation;
      refreshing = true;
      void loadDialogue(g, select('dialogue-actor').value, true).finally(() => { if (valid(g)) refreshing = false; });
    }, 2200);
  }
  return {
    openDialogue: (id = '') => open('dialogue', id),
    openMayor: () => open('dialogue', '', 'mayor'),
    refreshMayor: async () => {
      try {
        const data = await request<{ actors: Actor[] }>('targets');
        return data.actors.some(actor => actor.role === 'mayor' && actor.ready);
      } catch { return false; }
    },
    close: () => { if (modal.open) modal.close(); },
  };
}
