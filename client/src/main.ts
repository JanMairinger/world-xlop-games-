import { gateText, nearbyGate } from './gates';
import './style.css';
import { dreamAdventure, mountAdventureNavigation } from './adventure-nav';
import { mountAdventureMap } from './adventure-map';
import './adventure-navigation.css';
import { mountCombat } from './combat';
import './combat.css';
import { mountDream } from './dream';
import { mountExplorer } from './explorer';
import { mountCivilization } from './civilization';
import { mountImagination } from './imagination';
import { makeBoard, type Board } from './game';
import { mountGameMode, type Direction as LocalDirection } from './game-mode';
import { mountRetro } from './retro-mode';
import { MOVE_ACK_DEADLINE, WalkClock } from './walk';
import { mountOverview } from './overview';
import { mountProfile, savedProfile, type Profile } from './profile';
import { biomeLabels, parsePacket, regionFits, type ActorKind, type DreamCombatState, type LifeState, type OverviewRegion, type Player, type Point, type Region, type World } from './protocol';

const node = <T extends HTMLElement>(selector: string) => {
  const match = document.querySelector<T>(selector);
  if (!match) throw new Error('Chybí prvek: ' + selector);
  return match;
};
const gameCanvas = node('#game-canvas');
const landing = node('#landing');
const coords = node('#coords');
const regionLocation = node('[data-testid=region-location]');
const genesisHint = node('[data-testid=genesis-hint]');
const regionProposal = node('[data-testid=region-proposal]');
const regionForm = node<HTMLFormElement>('[data-testid=region-name-form]');
const regionName = node<HTMLInputElement>('#region-name');
const regions = new Map<string, Region>();
const atlas = mountOverview(setFollowing, stopForOverlay, () => !following && state==='online' && !!dream.location() && adventureMap.open());
const civilization = mountCivilization(send);
let worldOverview: OverviewRegion[] = [];
function refreshAtlas() {
  const merged = new Map(worldOverview.map(r => [r.id, r]));
  for (const r of regions.values()) {
    if (!r.regionId && r.discovered && !merged.has(r.id)) merged.set(r.id, { ...r, discovered: true });
  }
  atlas.setRegions([...merged.values()]);
}
let namingRegion = '';
const connection = node('[data-testid=connection]');
const joinForm = node<HTMLFormElement>('#join-form');
const nickInput = node<HTMLInputElement>('#nickname');
const joinButton = node<HTMLButtonElement>('[data-testid=join]');
const feedback = node('#feedback');
const presence = node('#presence');
const playerCount = node('#player-count');
const playerList = node('#player-list');
const touchPad = node('#touch-pad');
const keyboardHint = node('#keyboard-hint');
const actions = node('#local-interactions');
const chatForm = node<HTMLFormElement>('#chat-form');
const chatInput = node<HTMLInputElement>('#chat-input');
const chatSend = node<HTMLButtonElement>('[data-testid=chat-send]');
const chatLog = node('#chat-log');
const chatAddress = node<HTMLButtonElement>('[data-testid=chat-address]');
const cameraControls = node('[data-testid=camera-controls]');
const cameraStatus = node('[data-testid=camera-status]');
const returnCamera = node<HTMLButtonElement>('[data-testid=return-camera]');
const mayorLabel = node('[data-testid=mayor-label]');
let following = '';
let currentPlayers: Player[] = [];
const lifeLabels: Record<LifeState, string> = {
  exploring: 'Zkoumá', resting: 'Odpočívá', replying: 'Odpovídá', idle: 'Čeká', offline: 'Offline',
};
const dialog = node<HTMLDialogElement>('#lore-dialog');
const liveMayor = node<HTMLButtonElement>('[data-testid=live-mayor]');
const imagination = mountImagination(stopForOverlay);

const storageKey = 'xlop-world-guest-v1';
const accountKey = 'xlop-world-join-profile-v1';
let account: Profile | undefined;
function storeAccountMode(enabled: boolean) {
  try { if (enabled) sessionStorage.setItem(accountKey, 'true'); else sessionStorage.removeItem(accountKey); } catch { /* Optional. */ }
}
function savedAccountMode() {
  try { return sessionStorage.getItem(accountKey) === 'true'; } catch { return false; }
}
type Guest = { nickname: string; token?: string };
type Status = 'offline' | 'joining' | 'online' | 'reconnecting';
const steps: Record<LocalDirection, Point> = {
  left: { x: -1, y: 0 }, right: { x: 1, y: 0 }, up: { x: 0, y: -1 }, down: { x: 0, y: 1 },
};
const keys: Record<string, LocalDirection> = {
  ArrowLeft: 'left', KeyA: 'left', ArrowRight: 'right', KeyD: 'right',
  ArrowUp: 'up', KeyW: 'up', ArrowDown: 'down', KeyS: 'down',
};
let state: Status = 'offline', guest: Guest | undefined, socket: WebSocket | undefined;
let reconnectTimer = 0, welcomeTimer = 0, retries = 0;
let board: Board | undefined, map: World | undefined, self = '';
const walk = new WalkClock();
let holdTimer = 0, ackTimer = 0;
let heldDirection: LocalDirection | undefined;
const heldKeys = new Map<string, LocalDirection>();
const gameMode = mountGameMode({
  canvas: gameCanvas, stop: stopMoving, action: modeAction,
  startFire: () => combat.startFire(), stopFire: () => combat.stopFire(),
  unlockLook: () => retro.unlock(), suspendLook: () => retro.suspend(),
  steer(direction) { if (direction) makeHold(direction); else stopHold(); },
});
const retroFeedback = node('#retro-feedback');
const retro = mountRetro({
  host: gameCanvas, regions: () => regions.values(), stop: stopMoving, action: modeAction,
  resumeClassic: active => board?.visible(active),
  blocksLook: () => gameMode.blocksMove(),
  cameraChanged: (active,heading) => adventureNav.rotation(active,heading),
  feedback(text) {
    retroFeedback.textContent = text;
    retroFeedback.hidden = !text;
    notice(text);
  },
});
const actionLabel = node('#mode-action-label');
const actionButton = node<HTMLButtonElement>('[data-testid=mode-action]');
const civilizationPanel = node<HTMLElement>('[data-testid=civilization-panel]');
const pickups = node('[data-testid=civilization-objects]');
const buildings = node('[data-testid=civilization-building-list]');

const adventureNav = mountAdventureNavigation(gameCanvas,{
  regions:()=>regions.values(),
  selection:id=>adventureMap.selection(id),
  orientation:(p,bearing)=>adventureMap.position(p,bearing),
});
const adventureMap = mountAdventureMap({
  choose:adventureNav.choose, stop:stopForOverlay, focus:()=>gameCanvas.focus({preventScroll:true}),
  openAtlas:atlas.openWorld,
  regions:function* () {
    if(map) yield {id:'base',x:0,y:0,width:map.width,height:map.height,tiles:map.tiles};
    yield* regions.values();
  },
});
const dream = mountDream(send, stopForOverlay, () => gameCanvas.focus({ preventScroll: true }), refreshModeAction,
  {choose:adventureNav.choose,selected:adventureNav.selected,openMap:adventureMap.open}, () => combat.useTraining());
let dreamState: Parameters<typeof dreamAdventure>[0];
let combatState: DreamCombatState | undefined;
function applyAdventure(packet?: Parameters<typeof dreamAdventure>[0]) {
  dreamState=packet;
  paintAdventure();
}
function paintAdventure() {
  const view=dreamAdventure(dreamState,combatState);
  adventureMap.apply(view);
  adventureNav.apply(view);
  node('[data-testid=open-overview]').textContent=view?.bounds ? 'Mapa Snění' : 'Přehled světa';
}

let facing2D: LocalDirection = 'up';
const combat = mountCombat(gameCanvas,{send,swing:retro.swingCombat,changed:refreshModeAction,
  confirmTraining: () => window.confirm('Začít trénink proti deseti strážcům? Relikvie a příběh zůstanou beze změny. Pokus skončí odchodem z hradu nebo odpojením.'),
  canFire: () => !document.hidden && !gameMode.blocksMove() && !document.querySelector('dialog[open]'),
  facing: () => retro.active() ? retro.move('up') : facing2D});
function applyCombat(next?: DreamCombatState) {
  const prev=combatState?.phase;
  combatState=next;
  if (prev!==next?.phase && (prev==='treasure'||next?.phase==='treasure')) paintAdventure();
  // Combat and its HUD are always private to the controlled player.
  const visible=following ? undefined : next;
  board?.setCombat(visible); retro.setCombat(visible); combat.apply(visible); dream.training(visible?.training);
}
const explorer = mountExplorer(send, p => { board?.setQuest(p); retro.setQuest(p); },
  () => gameCanvas.focus({ preventScroll: true }), refreshModeAction);

function nearbyAction() {
  const objectiveCombat=combat.nearby();
  if (objectiveCombat) return objectiveCombat;
  const adventure = dream.nearby(false);
  if (adventure) return adventure;
  const objective = explorer.nearby();
  if (objective) return objective;
  const entry = dream.nearby();
  if (entry) return entry;
  const readyItems = pickups.querySelectorAll<HTMLButtonElement>('button:not(:disabled)');
  const readyBuildings = buildings.querySelectorAll<HTMLButtonElement>('button:not(:disabled)');
  const pickup = readyItems[0], building = readyBuildings[0];
  const me = currentPlayers.find(p => p.id === self);
  const near = (p: Point) => !!me && Math.abs(me.x - p.x) + Math.abs(me.y - p.y) <= 1;
  if (readyBuildings.length + readyItems.length > 1) return { label: 'Prozkoumat', run: gameMode.showInventory };
  if (pickup) return { label: 'Sebrat', run: () => pickup.click() };
  if (building) return { label: 'Prohlédnout', run: () => { gameMode.showInventory(); building.click(); } };
  if (map && near(map.sign)) return { label: 'Cedule', run: () => lore('sign') };
  if (map && near(map.mayor)) return { label: 'Pověst', run: () => lore('mayor') };
  return undefined;
}

function refreshModeAction() {
  if (state !== 'online') return;
  const target = nearbyAction();
  const label = target?.label ?? 'Akce';
  if (actionLabel.textContent !== label) actionLabel.textContent = label;
  actionButton.setAttribute('aria-label', target ? label + ' v okolí' : 'Akce v okolí');
  actionButton.disabled = !target;
}

function modeAction() {
  if (state === 'online' && !document.querySelector('dialog[open]')) nearbyAction()?.run();
}

// Only observe the existing panel's changes, not the canvas or game frames.
const actionObserver = new MutationObserver(refreshModeAction);
actionObserver.observe(civilizationPanel, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'disabled'] });

function setStatus(next: Status) {
  state = next;
  connection.dataset.state = next;
  connection.textContent = {
    online: 'Připojeno', offline: 'Nepřipojeno',
    joining: 'Připojuji…', reconnecting: 'Obnovuji spojení…',
  }[next];
  const online = next === 'online';
  explorer.status(online);
  dream.status(online);
  adventureNav.online(online && !following);
  if (!online) { adventureMap.close(); applyCombat(); }
  const sessionShown = online || (next === 'reconnecting' && (!!guest?.token || !!account));
  joinForm.hidden = sessionShown;
  presence.hidden = !sessionShown;
  joinButton.disabled = next === 'joining' || next === 'reconnecting';
  nickInput.disabled = joinButton.disabled;
  chatInput.disabled = !online;
  chatSend.disabled = !online;
  chatAddress.hidden = !online;
  actions.hidden = !online;
  keyboardHint.hidden = !online;
  touchPad.hidden = !online;
  gameMode.status(next);
  retro.status(next);
  gameMode.feedback(next === 'reconnecting' ? 'Obnovuji spojení…' : '');
  if (!online) { stopMoving(); resetWalk(); setFollowing(''); }
  refreshModeAction();
  updateRegionUI();
}

function notice(message = '') {
  feedback.textContent = message;
  feedback.hidden = !message;
  gameMode.feedback(message);
}

function readGuest(): Guest | undefined {
  try {
    const value = JSON.parse(sessionStorage.getItem(storageKey) ?? 'null') as Guest | null;
    return value && typeof value.nickname === 'string' &&
      typeof value.token === 'string' && value.token ? value : undefined;
  } catch { return undefined; }
}

function persistGuest() {
  try {
    if (guest?.token) sessionStorage.setItem(storageKey, JSON.stringify(guest));
    else sessionStorage.removeItem(storageKey);
  } catch { /* Still playable in a browser with storage disabled. */ }
}

function lore(what: 'sign' | 'mayor') {
  if (!map || !dialog.isConnected || dialog.open || state !== 'online') return;
  stopForOverlay();
  const mayor = what === 'mayor';
  node('#lore-portrait').textContent = mayor ? '✦' : '⚑';
  node('#lore-type').textContent = mayor ? 'MÍSTNÍ POVĚST · PŘEDEM NAPSANÝ DIALOG' : 'ZÁZNAM VESNICE · NEOVĚŘENO';
  node('#lore-title').textContent = mayor ? map.mayor.name : 'Cedule Gemma Village';
  node('#lore-body').textContent = mayor ? map.mayor.dialogue : map.sign.text;
  liveMayor.hidden = true;
  dialog.showModal();
  if (mayor && account) void imagination.refreshMayor().then(ready => {
    if (dialog.open && node('#lore-title').textContent === map?.mayor.name) liveMayor.hidden = !ready;
  });
}
liveMayor.addEventListener('click', () => {
  dialog.close();
  imagination.openMayor();
});
node('[data-testid=interact-mayor]').addEventListener('click', () => lore('mayor'));
node('[data-testid=interact-sign]').addEventListener('click', () => lore('sign'));

function regionAt(p: Point) {
  return [...regions.values()].find(r => p.x >= r.x && p.x < r.x + r.width &&
    p.y >= r.y && p.y < r.y + r.height);
}

function updateRegionUI() {
  const who = currentPlayers.find(p => p.id === (following || self));
  const inside = !!(map?.genesis && state === 'online' && who);
  regionLocation.hidden = !inside;
  const region = who && inside ? regionAt(who) : undefined;
  const inVillage = who && map && who.x >= 0 && who.y >= 0 && who.x < map.width && who.y < map.height;
  const label = !inside ? '' : (!following ? dream.location() : undefined) ?? (inVillage ? map?.name ?? 'Gemma Village' :
    region?.name ?? (region?.discovered ? (region.biome ? biomeLabels[region.biome] : 'Objevená oblast bez názvu') : 'Neprozkoumaná oblast'));
  if (regionLocation.textContent !== label) regionLocation.textContent = label;
  gameMode.location(label || map?.name || 'Gemma Village', coords.textContent ?? '');
  refreshModeAction();
  gameCanvas.dataset.regionId = region?.regionId ?? region?.id ?? '';
  const editable = inside && !dream.location() && !following && account && region?.discovered && !region.name
    ? (region.regionId ?? region.id) : '';
  const exit = nearbyGate(map, who);
  const showReturn = !!(who && map?.genesis && !inVillage);
  if (dream.location() && !following) {
    genesisHint.textContent = 'Snění: vyber si cíl na mapě nebo v deníku.';
  } else if (exit) {
    genesisHint.textContent = `${exit.returning ? 'Návrat' : 'Průchod'} · ${exit.road}: ${gateText(exit)}.`;
  } else if (showReturn) {
    genesisHint.textContent = 'Zpět ke Gemmě? Souřadnice bran hledej v Přehledu světa.';
  } else genesisHint.textContent = 'Brána z vesnice je na východě (X 29 / Y 11).';
  if (namingRegion !== editable) {
    namingRegion = editable;
    regionName.value = '';
  }
  regionForm.hidden = !editable;
  genesisHint.hidden = !(inside && !following && (exit || inVillage || showReturn));
  const proposal = editable && region?.suggestedName ? 'Návrh AI: ' + region.suggestedName : '';
  regionProposal.hidden = !proposal;
  if (regionProposal.textContent !== proposal) regionProposal.textContent = proposal;
}

function rememberRegion(region: Region) {
  for (const known of regions.values()) {
    if (known.id === region.id) continue;
    if (region.x < known.x + known.width && known.x < region.x + region.width &&
        region.y < known.y + known.height && known.y < region.y + region.height) return;
  }
  // 0.4.0 fits comfortably; bound client memory even if a future server sends more.
  if (!regions.has(region.id) && regions.size >= 24) {
    // The legacy Genesis packets are sent once per connection, whereas
    // chunked terrain is resent after leaving/re-entering its local window.
    const oldest = [...regions.values()].find(r => r.regionId)?.id ?? regions.keys().next().value;
    if (oldest !== undefined) {
      regions.delete(oldest); board?.removeRegion(oldest); retro.removeRegion(oldest);
    }
  }
  regions.delete(region.id);
  regions.set(region.id, region);
  board?.setRegion(region);
  retro.setRegion(region);
  adventureNav.terrain(); adventureMap.refresh();
  if (!region.regionId) refreshAtlas();
  updateRegionUI();
}

regionForm.addEventListener('submit', event => {
  event.preventDefault();
  const name = regionName.value.trim();
  if (account && namingRegion && name) send({ type: 'name_region', region_id: namingRegion, name });
});

function setFollowing(id: string) {
  const previous = following;
  following = id;
  const target = currentPlayers.find(p => p.kind === 'ai' && p.id === id);
  if (!target) following = '';
  if (map?.evolution && previous !== following) send({ type: 'follow_region', actor_id: following || null });
  atlas.setPlayers(currentPlayers, self, following);
  board?.follow(following);
  retro.follow(following);
  adventureNav.online(state==='online' && !following);
  applyCombat(combatState);
  if (following) adventureMap.close();
  gameCanvas.dataset.followId = following;
  updateRegionUI();
  cameraControls.hidden = !following;
  cameraStatus.textContent = target ? 'Sleduješ: ' + target.nickname : '';
  for (const item of playerList.querySelectorAll<HTMLButtonElement>('[data-testid=follow-ai]')) {
    item.setAttribute('aria-pressed', String(item.dataset.actorId === following));
  }
}

returnCamera.addEventListener('click', () => {
  setFollowing('');
  gameCanvas.focus({ preventScroll: true });
});

chatAddress.addEventListener('click', () => {
  const available = currentPlayers.filter(p => p.kind === 'ai' && p.life_state !== 'offline');
  imagination.openDialogue(available.length === 1 ? available[0].id : '');
});

function showPlayers(players: Player[]) {
  const actual = players.filter(p => p && typeof p.id === 'string' &&
    typeof p.nickname === 'string' && Number.isInteger(p.x) && Number.isInteger(p.y));
  currentPlayers = actual;
  const me = actual.find(p => p.id === self);
  civilization.setPlayer(me, !!account);
  const oldRows = new Map(Array.from(playerList.children).map(entry => [((entry as HTMLElement).dataset.playerId ?? ''), entry as HTMLElement]));
  const liveMayor = actual.some(p => p.kind === 'ai' && p.role === 'mayor' && p.life_state !== 'offline');
  mayorLabel.textContent = liveMayor ? 'Původní pověst' : 'Pověst starostky';
  gameCanvas.dataset.players = JSON.stringify(actual);
  gameCanvas.dataset.selfId = self;
  if (me) {
    if (feedback.textContent === 'Nový kraj se připravuje. Zkus stejný krok za chvilku.' &&
        (gameCanvas.dataset.x !== String(me.x) || gameCanvas.dataset.y !== String(me.y))) notice();
    gameCanvas.dataset.x = String(me.x);
    gameCanvas.dataset.y = String(me.y);
    coords.textContent = 'X ' + String(me.x).padStart(2, '0') + ' / Y ' + String(me.y).padStart(2, '0');
  } else {
    delete gameCanvas.dataset.x;
    delete gameCanvas.dataset.y;
    coords.textContent = '··· / ···';
  }
  playerCount.textContent = String(actual.length);
  for (const p of actual) {
    let entry = oldRows.get(p.id);
    oldRows.delete(p.id);
    if (!entry || entry.dataset.kind !== (p.kind ?? 'human')) {
      entry?.remove();
      entry = document.createElement('li');
      entry.className = 'player';
      entry.dataset.testid = 'player';
      entry.dataset.playerId = p.id;
      entry.dataset.kind = p.kind ?? 'human';
      const identity = document.createElement('div'), nickname = document.createElement('span');
      identity.className = 'player-identity';
      nickname.className = 'player-name';
      identity.append(nickname);
      entry.append(identity);
      if (p.kind === 'ai') {
        const details = document.createElement('span');
        details.className = 'player-detail';
        details.dataset.testid = 'actor-life';
        identity.append(details);
        const tools = document.createElement('div');
        tools.className = 'player-tools';
        const follow = document.createElement('button');
        follow.type = 'button';
        follow.className = 'text-btn actor-dialogue';
        follow.dataset.testid = 'follow-ai';
        follow.dataset.actorId = p.id;
        follow.textContent = 'Sledovat';
        follow.addEventListener('click', () => {
          if (state !== 'online') return;
          setFollowing(following === p.id ? '' : p.id);
          gameCanvas.scrollIntoView({ block: 'center' });
          gameCanvas.focus({ preventScroll: true });
        });
        tools.append(follow);
        if (account) {
          const speak = document.createElement('button');
          speak.type = 'button';
          speak.className = 'text-btn actor-dialogue';
          speak.dataset.testid = 'address-ai';
          speak.textContent = 'Oslovit';
          speak.addEventListener('click', () => imagination.openDialogue(p.id));
          tools.append(speak);
        }
        entry.append(tools);
      }
      playerList.append(entry);
    }
    entry.dataset.self = String(p.id === self);
    entry.dataset.x = String(p.x);
    entry.dataset.y = String(p.y);
    const name = (p.kind === 'ai' ? (p.role === 'mayor' ? 'Živá starostka · ' : 'AI · ') : p.kind === 'npc' ? 'NPC · ' : '') +
      p.nickname + (p.id === self ? ' · ty' : '');
    const nickname = entry.querySelector('.player-name')!;
    if (nickname.textContent !== name) nickname.textContent = name;
    if (p.kind === 'ai') {
      const details = entry.querySelector('.player-detail')!;
      const goal = typeof p.goal_label === 'string' ? p.goal_label.slice(0, 60) : '';
      const stateLabel = p.life_state && Object.hasOwn(lifeLabels, p.life_state) ? lifeLabels[p.life_state] : 'Připojena';
      const detail = `X ${p.x} / Y ${p.y} · ${stateLabel}${goal ? ' · ' + goal : ''}`;
      if (details.textContent !== detail) details.textContent = detail;
      entry.querySelector('[data-testid=follow-ai]')?.setAttribute('aria-label', 'Sledovat AI: ' + p.nickname);
      entry.querySelector('[data-testid=follow-ai]')?.setAttribute('aria-pressed', String(p.id === following));
      entry.querySelector('[data-testid=address-ai]')?.setAttribute('aria-label', 'Oslovit AI soukromě: ' + p.nickname);
    }
  }
  for (const entry of oldRows.values()) entry.remove();
  explorer.position(me);
  dream.position(me);
  combat.position(me);
  adventureNav.position(me);
  board?.setPlayers(actual, self);
  retro.setPlayers(actual, self);
  if (me && walk.observe(me)) settledStep();
  updateRegionUI();
  atlas.setPlayers(currentPlayers, self, following);
  if (following) {
    const target = actual.find(p => p.id === following && p.kind === 'ai');
    if (!target) setFollowing('');
    else if (cameraStatus.textContent !== 'Sleduješ: ' + target.nickname) setFollowing(following);
  }
}

function showChat(nickname: string, text: string, kind: ActorKind = 'human', dreamPrivate = false) {
  chatLog.querySelector('.chat-empty')?.remove();
  const closeToBottom = chatLog.scrollHeight - chatLog.scrollTop - chatLog.clientHeight < 34;
  const line = document.createElement('p');
  line.className = 'chat-entry';
  line.dataset.kind = kind;
  if (dreamPrivate) line.dataset.private = 'dream';
  const name = document.createElement('strong');
  name.textContent = (kind === 'ai' ? 'AI · ' : kind === 'npc' ? 'NPC · ' : '') + nickname + ': ';
  line.append(name, document.createTextNode(text));
  chatLog.append(line);
  while (chatLog.childElementCount > 80) chatLog.firstElementChild?.remove();
  if (closeToBottom) chatLog.scrollTop = chatLog.scrollHeight;
}

function send(payload: object): boolean {
  if (!socket || socket.readyState !== WebSocket.OPEN || socket.bufferedAmount > 8192) return false;
  socket.send(JSON.stringify(payload));
  return true;
}

function releaseSocket() {
  window.clearTimeout(welcomeTimer);
  const old = socket;
  socket = undefined;
  if (old && old.readyState < WebSocket.CLOSING) old.close();
}

function cancelReconnect() {
  window.clearTimeout(reconnectTimer);
  reconnectTimer = 0;
}

function leaveSession(preserveName = true) {
  explorer.reset();
  adventureNav.reset();
  adventureMap.close();
  imagination.close(); civilization.reset(); retro.setCivilization();
  dream.apply(); applyAdventure(); board?.setDream(); retro.setDream(); applyCombat();
  if (preserveName && guest) nickInput.value = guest.nickname;
  cancelReconnect();
  releaseSocket();
  guest = undefined;
  account = undefined;
  storeAccountMode(false);
  self = '';
  retries = 0;
  persistGuest();
  retro.setWorld(undefined);
  retroFeedback.hidden = true;
  showPlayers([]);
  board?.destroy();
  board = undefined;
  map = undefined;
  regions.clear(); worldOverview = []; atlas.setWorld(undefined);
  gameCanvas.setAttribute('aria-label', 'Mapa Gemma Village');
  landing.hidden = false;
  if (dialog.open) dialog.close();
  const empty = document.createElement('p');
  empty.className = 'chat-empty';
  empty.textContent = 'Každá vesnice potřebuje první pozdrav.';
  chatLog.replaceChildren(empty);
  chatInput.value = '';
  setStatus('offline');
}

function retry() {
  if (!guest?.token && !account) {
    leaveSession();
    notice('Vesnice teď neodpovídá. Zkus vstoupit znovu.');
    return;
  }
  cancelReconnect();
  setStatus('reconnecting');
  if (navigator.onLine) reconnectTimer = window.setTimeout(connect, Math.min(8000, 350 * 2 ** retries++));
}

function connect() {
  cancelReconnect();
  if ((!guest && !account) || socket) return;
  if (!navigator.onLine) { retry(); return; }
  setStatus(guest?.token || (account && retries > 0) ? 'reconnecting' : 'joining');
  const ws = new URL('/ws', window.location.href);
  ws.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const active = new WebSocket(ws);
  socket = active;
  welcomeTimer = window.setTimeout(() => {
    if (socket !== active) return;
    releaseSocket();
    retry();
  }, 6500);
  let joinTier = 6;
  const sendJoin = () => {
    const capabilities = joinTier === 6 ? { genesis: true, evolution: true, infinite: true, civilization: true, explorer: true, dream: true } : joinTier === 5 ? { genesis: true, evolution: true, infinite: true, civilization: true, explorer: true } : joinTier === 4 ? { genesis: true, evolution: true, infinite: true, civilization: true } : joinTier === 3 ? { genesis: true, evolution: true, infinite: true } : joinTier === 2 ? { genesis: true, evolution: true } : joinTier === 1 ? { genesis: true } : {};
    if (account) send({ type: 'join', ...capabilities });
    else if (guest) send({ type: 'join', ...capabilities, nickname: guest.nickname, ...(guest.token ? { resumeToken: guest.token } : {}) });
  };
  active.addEventListener('open', () => {
    if (socket === active) sendJoin();
  });
  active.addEventListener('close', () => {
    if (socket !== active) return;
    window.clearTimeout(welcomeTimer);
    socket = undefined;
    stopMoving(); resetWalk();
    if (account) {
      const current = account;
      void savedProfile().then(profile => {
        if (account !== current || socket) return;
        if (!profile || profile.id !== current.id) {
          leaveSession(); notice('Přihlášení vypršelo. Otevři Profil a přihlas se znovu.');
        } else retry();
      }).catch(() => { if (account === current && !socket) retry(); });
    } else retry();
  });
  active.addEventListener('message', event => {
    if (socket !== active || (!guest && !account)) return;
    const packet = parsePacket(event.data);
    if (!packet) return;
    if (packet.type === 'welcome') {
      window.clearTimeout(welcomeTimer);
      retries = 0;
      self = packet.selfId;
      if (account && packet.selfId !== account.id) {
        leaveSession();
        notice('Identita se změnila. Otevři Profil a přihlas se znovu.');
        return;
      }
      if (guest) {
        guest = { nickname: packet.players.find(p => p.id === self)?.nickname ?? guest.nickname, token: packet.resumeToken };
        persistGuest();
      }
      civilization.reset(); board?.setCivilization(undefined); retro.setCivilization();
      dream.apply(); applyAdventure(); board?.setDream(); retro.setDream(); applyCombat();
      for (const id of regions.keys()) board?.removeRegion(id);
      regions.clear(); retro.clearRegions(); adventureNav.terrain(); adventureMap.refresh();
      const previousMap = map;
      map = packet.world;
      worldOverview = []; atlas.setWorld(map);
      if (!board || !previousMap || previousMap.id !== map.id || previousMap.tiles.join() !== map.tiles.join() ||
          previousMap.genesis?.width !== map.genesis?.width || previousMap.genesis?.height !== map.genesis?.height ||
          JSON.stringify(previousMap.infinite) !== JSON.stringify(map.infinite) ||
          JSON.stringify(previousMap.gateways) !== JSON.stringify(map.gateways)) {
        retro.setWorld(map);
        board?.destroy();
        gameCanvas.setAttribute('aria-label', map.genesis ? 'Mapa světa: Gemma Village a okolí' : 'Mapa Gemma Village');
        board = makeBoard(gameCanvas, map, lore);
      }
      explorer.connect(packet.questStage, !account, map.sign);
      showPlayers(packet.players);
      refreshAtlas();
      if (map.evolution && following) send({ type: 'follow_region', actor_id: following });
      landing.hidden = true;
      notice();
      setStatus('online');
      if (packet.dreamCombat) send({type:'dream_combat_enable',...(packet.combatEngine?{engine:true,...(packet.combatTraining?{arena:true}:{})}:{})});
      gameCanvas.focus({ preventScroll: true });
    } else if (packet.type === 'dream') {
      if (state === 'online') { dream.apply(packet); applyAdventure(packet); board?.setDream(packet); retro.setDream(packet); updateRegionUI(); }
    } else if (packet.type === 'dream_combat') {
      if (state === 'online') applyCombat(packet);
    } else if (packet.type === 'dream_combat_idle') {
      if (state === 'online') applyCombat();
    } else if (packet.type === 'dream_hint') {
      if (state === 'online') showChat(packet.source === 'fallback' ? 'Průvodce · soukromě' : 'Gemma · soukromě', packet.text, 'ai', true);
    } else if (packet.type === 'quest') {
      if (state === 'online') explorer.progress(packet.stage);
    } else if (packet.type === 'region') {
      if (state === 'online' && map && regionFits(packet.region, map)) rememberRegion(packet.region);
    } else if (packet.type === 'civilization_building') {
      if (state === 'online') civilization.showBuilding(packet);
    } else if (packet.type === 'civilization') {
      if (state === 'online') { civilization.apply(packet); board?.setCivilization(packet); retro.setCivilization(packet); }
    } else if (packet.type === 'overview') {
      if (state === 'online' && map?.evolution) { worldOverview = packet.regions; refreshAtlas(); }
    } else if (packet.type === 'players') {
      if (state === 'online') showPlayers(packet.players);
    } else if (packet.type === 'chat') {
      if (state === 'online') showChat(packet.nickname, packet.text, packet.kind);
    } else if (packet.type === 'error') {
      // A cached 0.4 client can still connect while a staging server rolls
      // back to a version that rejects new join fields.
      if (joinTier > 0 && state !== 'online' && packet.code === 'invalid_join') {
        joinTier -= 1;
        sendJoin();
        return;
      }
      if (packet.code === 'session_active' && (state === 'reconnecting' || !!account)) {
        releaseSocket();
        notice('Předchozí spojení ještě končí. Zkouším to znovu.');
        retry();
        return;
      }
      if (packet.code === 'invalid_follow' && following) setFollowing('');
      if (packet.code === 'invalid_resume') {
        leaveSession();
        notice('Tuto relaci už nejde obnovit. Vstup jako nový host.');
        return;
      }
      if (account && ['auth_required', 'session_expired', 'invalid_session', 'invalid_auth'].includes(packet.code)) {
        leaveSession();
        notice('Přihlášení vypršelo. Otevři Profil a přihlas se znovu.');
        return;
      }
      if (state === 'joining') {
        leaveSession();
        notice(packet.code.includes('nick') ? 'Použij přezdívku o délce 2 až 24 znaků.' :
          'Vstup se nezdařil. Zkontroluj přezdívku a zkus to znovu.');
        return;
      }
      if (walk.awaiting && ['blocked', 'move_rate', 'region_preparing', 'region_unavailable', 'world_limit', 'invalid_move'].includes(packet.code)) {
        walk.reject();
        // A held 3D direction can become a different world direction when
        // turning the camera at a wall. It stays bound to the same cadence.
        if (!['blocked', 'region_preparing', 'move_rate'].includes(packet.code)) {
          window.clearTimeout(ackTimer);
          ackTimer = 0;
          stopHold();
        } else settledStep();
      }
      if (packet.code === 'blocked' || packet.code === 'move_rate') return;
      if (packet.code.startsWith('dream_combat_')) {
        notice(packet.message?.slice(0,150) || 'Bojová akce teď není dostupná.');
        return;
      }
      if (packet.code.startsWith('dream_')) {
        const message = packet.message?.slice(0,360) || 'Tato akce teď není dostupná.';
        if (!dream.error(message)) notice(message);
        return;
      }
      if (packet.code === 'quest_far') { notice('Přistup k označenému místu.'); return; }
      if (packet.code === 'quest_rate') { notice('S další akcí výpravy chvíli počkej.'); return; }
      if (packet.code.startsWith('building_') || packet.code === 'invalid_building') {
        civilization.buildingError(packet.message?.slice(0,160) || 'Stavbu se nepodařilo prohlédnout.');
        return;
      }
      if (packet.code.startsWith('object_') || packet.code === 'invalid_object') {
        const message = packet.message?.slice(0,200) || 'Předmět se nepodařilo přesunout.';
        civilization.reject(message);
        notice(message);
        return;
      }
      notice({
        chat_rate: 'Zpráv posíláš moc rychle. Chvilku počkej.',
        world_limit: 'Tady končí současný rozsah světa. Zkus jinou cestu.',
        region_unavailable: 'Uložená oblast teď není dostupná. Zkus připojení později.',
        region_preparing: 'Nový kraj se připravuje. Zkus stejný krok za chvilku.',
        invalid_follow: 'Tuto postavu už na mapě nejde sledovat.',
        invalid_region_name: 'Název se nepodařilo uložit. Zkontroluj oblast a zkus jiný název.',
        invalid_chat: 'Zpráva není platná nebo je příliš dlouhá.',
        invalid_move: 'Touto cestou se nedá jít.',
      }[packet.code] ?? 'Vesnice tento požadavek nepřijala.');
    }
  });
}

window.addEventListener('offline', () => {
  if (!guest && !account) return;
  releaseSocket();
  retry();
});
window.addEventListener('online', () => {
  if (state === 'reconnecting' && !socket) connect();
});

joinForm.addEventListener('submit', event => {
  event.preventDefault();
  if (state !== 'offline') return;
  const nickname = nickInput.value.trim().normalize('NFC');
  if ([...nickname].length < 2 || [...nickname].length > 24 ||
    !/^[\p{L}\p{M}\p{N} _-]+$/u.test(nickname) || !/[\p{L}\p{N}]/u.test(nickname)) {
    notice('Přezdívka potřebuje 2 až 24 znaků. Povolená jsou písmena, číslice, mezera, spojovník a podtržítko.');
    nickInput.focus();
    return;
  }
  notice();
  guest = { nickname };
  connect();
});
node('[data-testid=leave]').addEventListener('click', () => {
  leaveSession();
  notice();
  nickInput.focus({ preventScroll: true });
});
chatForm.addEventListener('submit', event => {
  event.preventDefault();
  if (state !== 'online') return;
  const text = chatInput.value.trim();
  if (!text || [...text].length > 200) return;
  if (send({ type: 'chat', text })) {
    chatInput.value = '';
    notice();
  }
});

function step(direction: LocalDirection) {
  if (state !== 'online' || document.hidden || gameMode.blocksMove() || document.querySelector('dialog[open]') ||
      (gameMode.active() && document.activeElement?.matches('input, textarea, select, [contenteditable=true]'))) return;
  const now = performance.now();
  if (walk.awaiting || walk.remaining(now) > 0) return;
  const me = currentPlayers.find(player => player.id === self);
  if (!me) return;
  facing2D = retro.move(direction);
  const position = steps[facing2D];
  if (send({ type: 'move', dx: position.x, dy: position.y })) {
    walk.sent(now, me);
    if (following) setFollowing('');
    ackTimer = window.setTimeout(() => {
      // We cannot safely retry a move with an unknown outcome. Rejoin to
      // recover the server position and wait for a fresh player input.
      stopMoving();
      releaseSocket();
      retry();
    }, MOVE_ACK_DEADLINE);
  }
}
function pumpWalk() {
  window.clearTimeout(holdTimer);
  holdTimer = 0;
  if (!heldDirection || walk.awaiting) return;
  const delay = walk.remaining(performance.now());
  if (delay > 0) holdTimer = window.setTimeout(pumpWalk, Math.ceil(delay));
  else step(heldDirection);
}
function settledStep() {
  window.clearTimeout(ackTimer);
  ackTimer = 0;
  pumpWalk();
}
function resetWalk() {
  window.clearTimeout(ackTimer);
  ackTimer = 0;
  walk.reset();
}
function makeHold(direction: LocalDirection) {
  heldDirection = direction;
  pumpWalk();
}
function stopHold() {
  heldDirection = undefined;
  window.clearTimeout(holdTimer);
  holdTimer = 0;
}
function stopMoving() {
  combat.stopFire();
  stopHold();
  heldKeys.clear();
  gameMode.stopJoystick();
}
function stopForOverlay() {
  stopMoving();
  retro.suspend();
}
window.addEventListener('blur', stopMoving);
document.addEventListener('visibilitychange', () => { if (document.hidden) stopMoving(); });
window.addEventListener('keydown', event => {
  if (event.defaultPrevented) return;
  if (state==='online' && !gameMode.blocksMove() && !document.querySelector('dialog[open]') &&
      !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey &&
      !(event.target as HTMLElement|null)?.matches('input, textarea, select, [contenteditable=true]')) {
    if (combat.key(event.code) || event.code==='KeyE' && combat.startFire()) {
      event.preventDefault(); return;
    }
  }
  if (retro.beforeKey(event, gameMode.active())) { event.preventDefault(); return; }
  if (event.code==='KeyE' && !gameMode.active() && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey &&
      !document.querySelector('dialog[open]') && !(event.target as HTMLElement|null)?.matches('input, textarea, select, [contenteditable=true]')) {
    const combatAction=combat.nearby();
    if (state==='online' && combatAction) { event.preventDefault(); combatAction.run(); return; }
  }
  const direction = keys[event.code];
  const target = event.target as HTMLElement | null;
  if (!direction || state !== 'online' || gameMode.blocksMove() || gameMode.hasPointer() ||
    document.querySelector('dialog[open]') || event.altKey || event.ctrlKey ||
    event.metaKey || target?.matches('input, textarea, select, [contenteditable=true]')) return;
  event.preventDefault();
  if (event.repeat || heldKeys.has(event.code)) return;
  heldKeys.set(event.code, direction);
  makeHold(direction);
});
window.addEventListener('keyup', event => {
  if (event.code==='KeyE') combat.stopFire();
  if (!heldKeys.has(event.code)) return;
  const last = [...heldKeys.keys()].at(-1);
  heldKeys.delete(event.code);
  if (last !== event.code) return;
  const direction = [...heldKeys.values()].at(-1);
  if (direction) makeHold(direction); else stopHold();
});
for (const direction of Object.keys(steps) as LocalDirection[]) {
  const button = node<HTMLButtonElement>('[data-testid=move-' + direction + ']');
  button.addEventListener('pointerdown', event => {
    if (gameMode.active() || !event.isPrimary || (event.pointerType === 'mouse' && event.button !== 0)) return;
    button.setPointerCapture(event.pointerId);
    makeHold(direction);
  });
  button.addEventListener('pointerup', stopHold);
  button.addEventListener('pointercancel', stopHold);
  button.addEventListener('lostpointercapture', stopHold);
  button.addEventListener('click', event => {
    // Assistive technology or keyboard activation does not emit pointerdown.
    if (event.detail === 0) step(direction);
  });
}
function enterAccount(profile: Profile) {
  if (account?.id === profile.id) return;
  leaveSession(false);
  account = profile;
  storeAccountMode(true);
  notice();
  connect();
}

mountProfile({
  enter: enterAccount,
  logout: () => { if (account) { leaveSession(false); notice('Profil odhlášen.'); } },
  save: profile => {
    if (account?.id === profile.id) {
      account = profile;
      releaseSocket();
      retry();
    }
  },
  stop: stopForOverlay,
});

if (savedAccountMode()) {
  void savedProfile().then(profile => {
    if (state !== 'offline' || guest || account) return;
    if (profile) enterAccount(profile);
    else storeAccountMode(false);
  }).catch(() => notice('Profil se nepodařilo obnovit. Otevři ho a zkus to znovu.'));
} else {
  guest = readGuest();
  if (guest) {
    nickInput.value = guest.nickname;
    connect();
  }
}
