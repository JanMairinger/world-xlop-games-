export type Point = { x: number; y: number };
export type ActorKind = 'human' | 'ai' | 'npc';
export type LifeState = 'exploring' | 'resting' | 'replying' | 'idle' | 'offline';
export type Player = Point & {
  id: string; nickname: string; kind?: ActorKind; avatar?: string;
  life_state?: LifeState; goal_label?: string | null; role?: 'mayor' | 'director' | 'companion';
};
export type GenesisBounds = { width: number; height: number };
export type WorldBounds = GenesisBounds & { minX: number; minY: number };
export type Gateway = Point & { dx: number; dy: number; toX: number; toY: number };
export const biomeLabels = { forest: 'Les', meadow: 'Louka', mountain: 'Hory',
  wetland: 'Mokřady', desert: 'Poušť', snow: 'Sněžná krajina', mystic: 'Tajemná krajina' } as const;
export type Biome = keyof typeof biomeLabels;
export const landmarkLabels = { grove: 'Háj', spring: 'Pramen', peak: 'Vrchol', ruins: 'Zřícenina',
  oasis: 'Oáza', obelisk: 'Obelisk' } as const;
export type LandmarkKind = keyof typeof landmarkLabels;
export type TerrainLandmark = Point & { kind: LandmarkKind };
export type OverviewRegion = Point & GenesisBounds & {
  id: string; name?: string; biome?: Biome; version?: number; discovered: true;
};
export type Region = Point & GenesisBounds & {
  id: string; tiles: string[]; heights?: string[]; name?: string; suggestedName?: string; discovered?: boolean; regionId?: string; biome?: Biome; landmark?: TerrainLandmark; version?: number;
};
export type World = {
  id: string; name: string; tileSize: number; width: number; height: number;
  tiles: string[]; spawn: Point; founded?: string; genesis?: GenesisBounds; evolution?: boolean; gateway?: Point; infinite?: WorldBounds; gateways?: Gateway[];
  mayor: Point & { name: string; dialogue: string };
  sign: Point & { population: number; text: string };
};
export type ObjectKind = 'snow_bloom' | 'river_stone' | 'sun_seed';
export type BuildingKind = 'house' | 'well' | 'market' | 'ruins';
export type Settlement = {
  version: 1; name: string; kind: 'hamlet' | 'village' | 'town';
  buildings: (Point & { kind: BuildingKind; id?: string })[]; paths: Point[];
};
export type Civilization = {
  type: 'civilization'; request_id?: string; region: string | null; settlement: Settlement | null;
  objects: (Point & { id: string; kind: ObjectKind })[];
  inventory: { kind: ObjectKind; count: number }[];
};
export type BuildingInspection = {
  type: 'civilization_building'; region: string; building_id: string; label: string; text: string;
};
export const dreamSiteIds = ['west', 'east', 'south'] as const;
export type DreamSiteId = typeof dreamSiteIds[number];
export type DreamActorKind = 'ghost' | 'fairy' | 'animal';
export type DreamSite = Point & { id: DreamSiteId; name: string; kind: 'grove' | 'cave' | 'chapel' | 'courtyard';
  actor: { name: string; kind: DreamActorKind } };
export const castleStyles = ['citadel', 'spire', 'bastion'] as const;
export type CastleStyle = typeof castleStyles[number];
export type DreamCastle = { version: 1; style: CastleStyle };
export type DreamClue = { id: DreamSiteId; rune: string; line: string };
export type DreamState = { type: 'dream'; title: string; legend: [string, string, string]; portal: Point;
  open: boolean; done: boolean; resolved?: boolean; clues: DreamClue[]; message?: string } &
  ({ inside: false; area?: never; castle?: never; exit?: never; sites?: never; door?: never; finale?: never } | { inside: true; area: Point & GenesisBounds; castle?: DreamCastle; exit: Point;
    sites: [DreamSite, DreamSite, DreamSite]; door: Point & { name: string }; finale: Point });
export const combatWeapons = ['sword','auto','photon'] as const;
export type CombatWeapon = typeof combatWeapons[number];
export const guardPoses = ['idle','walk','guard','windup','attack','hit'] as const;
export type GuardPose = typeof guardPoses[number];
export type DreamCombatEvent = 'hit' | 'kill' | 'miss' | 'hurt' | 'ko' | 'claim' |
  'equip' | 'guard' | 'parry' | 'blocked' | 'empty' | 'reload' | 'loaded';
export type DreamCombatState = {
  type: 'dream_combat'; phase: 'fight' | 'treasure' | 'claimed';
  hp: number; kills: number; total: 10;
  enemies: (Point & { id: number; hp: number; pose?: GuardPose })[]; chest: Point;
  loadout?: { weapon: CombatWeapon; ammo: number; reserve: number; reloading: boolean; guarding: boolean };
  trail?: Point[];
  training?: 'ready' | 'active' | 'complete';
  event?: DreamCombatEvent | null; seq?: number; message?: string;
};
const combatEvents = ['hit','kill','miss','hurt','ko','claim','equip','guard','parry','blocked','empty','reload','loaded'];
export type QuestStage = 0 | 1 | 2 | 3;
export type Response =
  | { type: 'quest'; stage: QuestStage }
  | Civilization
  | BuildingInspection
  | DreamState
  | DreamCombatState
  | { type: 'dream_combat_idle' }
  | { type: 'dream_hint'; text: string; source?: 'gemma' | 'fallback' }
  | { type: 'welcome'; world: World; selfId: string; resumeToken?: string; questStage?: QuestStage; dreamCombat?: boolean; combatEngine?: boolean; combatTraining?: boolean; players: Player[] }
  | { type: 'players'; players: Player[] }
  | { type: 'region'; region: Region }
  | { type: 'overview'; regions: OverviewRegion[] }
  | { type: 'chat'; playerId: string; nickname: string; text: string; kind?: ActorKind }
  | { type: 'error'; code: string; message: string };

const boundedInt = (n: unknown, min: number, max: number) =>
  typeof n === 'number' && Number.isInteger(n) && n >= min && n <= max;
const tilesValid = (map: { width: number; height: number; tiles: string[] }) =>
  Array.isArray(map.tiles) && map.tiles.length === map.height && map.tiles.every(row =>
    typeof row === 'string' && row.length === map.width && /^[.#T~=]+$/.test(row));
const idValid = (id: unknown): id is string =>
  typeof id === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(id);
const labelValid = (label: unknown) => label === undefined ||
  (typeof label === 'string' && label.length <= 120);
const biomeValid = (biome: unknown) => biome === undefined ||
  (typeof biome === 'string' && Object.hasOwn(biomeLabels, biome));
const infiniteMax = { minX: -128, minY: -128, width: 384, height: 320 };
export const mapBounds = (w?: World): WorldBounds =>
  w?.infinite ?? { minX: 0, minY: 0, width: w?.genesis?.width ?? w?.width ?? 1,
    height: w?.genesis?.height ?? w?.height ?? 1 };
const fits = (r: Point & GenesisBounds, b: WorldBounds) =>
  r.x >= b.minX && r.y >= b.minY &&
  r.x + r.width <= b.minX + b.width && r.y + r.height <= b.minY + b.height;
const outsideCore = (r: Point & GenesisBounds) =>
  r.x >= 128 || r.y >= 64 || r.x + r.width <= 0 || r.y + r.height <= 0;
const extentValid = (r: Point & GenesisBounds, version?: number) =>
  boundedInt(r.x, version === 3 ? -128 : 0, version === 3 ? 255 : 127) &&
  boundedInt(r.y, version === 3 ? -128 : 0, version === 3 ? 191 : 127) &&
  boundedInt(r.width, 1, version === 3 ? 32 : 128-r.x) &&
  boundedInt(r.height, 1, version === 3 ? 32 : 128-r.y) &&
  (version !== 3 || (fits(r, infiniteMax) && outsideCore(r)));
const infiniteValid = (b: WorldBounds) => !!b &&
  boundedInt(b.minX, -128, 0) && boundedInt(b.minY, -128, 0) &&
  boundedInt(b.width, 128-b.minX, 384) && boundedInt(b.height, 64-b.minY, 320) &&
  fits({ x: b.minX, y: b.minY, width: b.width, height: b.height }, infiniteMax);
const gatewaysValid = (list: Gateway[], b: WorldBounds) => Array.isArray(list) && list.length <= 8 &&
  list.every(g => !!g && boundedInt(g.dx,-1,1) && boundedInt(g.dy,-1,1) &&
    Math.abs(g.dx) + Math.abs(g.dy) === 1 && [g.x,g.y,g.toX,g.toY].every(Number.isInteger) &&
    fits({x:g.x,y:g.y,width:1,height:1}, b) && fits({x:g.toX,y:g.toY,width:1,height:1}, b));

const overviewValid = (r: OverviewRegion): r is OverviewRegion =>
  !!r && idValid(r.id) && extentValid(r, r.version) && labelValid(r.name) && biomeValid(r.biome) &&
  r.discovered === true && (r.version === undefined || boundedInt(r.version, 1, 3));
const regionValid = (r: Region | undefined): r is Region =>
  !!r && idValid(r.id) && extentValid(r, r.version) && tilesValid(r) && labelValid(r.name) &&
  labelValid(r.suggestedName) && biomeValid(r.biome) &&
  (r.heights === undefined || (r.version === 3 && Array.isArray(r.heights)
    && r.width === 8 && r.height === 8 && r.heights.length === 8
    && r.heights.every(row => typeof row === 'string' && /^[0-9]{8}$/.test(row)))) &&
  (r.version === undefined || boundedInt(r.version, 1, 3)) &&
  (r.version !== 3 || idValid(r.regionId)) &&
  (r.regionId === undefined || (idValid(r.regionId) && r.width === 8 && r.height === 8 &&
    (r.version === 3 || r.x >= 64) && r.x % 8 === 0 && r.y % 8 === 0)) &&
  (r.landmark === undefined || (!!r.landmark && Object.hasOwn(landmarkLabels, r.landmark.kind) &&
    boundedInt(r.landmark.x, r.x, r.x + r.width - 1) &&
    boundedInt(r.landmark.y, r.y, r.y + r.height - 1))) &&
  (r.discovered === undefined || typeof r.discovered === 'boolean');
export const regionFits = (r: Region, w: World): boolean => r.version === 3
  ? !!w.infinite && outsideCore(r) && fits(r, mapBounds(w))
  : !!w.genesis && (r.x >= w.width || r.y >= w.height) &&
      r.x + r.width <= w.genesis.width && r.y + r.height <= w.genesis.height;

export const overviewFits = (r: OverviewRegion, w: World) => r.version === 3
  ? !!w.infinite && outsideCore(r) && fits(r, mapBounds(w))
  : (r.x >= w.width || r.y >= w.height) && fits(r, {
    minX:0, minY:0, width:w.genesis?.width ?? w.width,height:w.genesis?.height ?? w.height,
  });


const pointValid = (p: Point) => !!p && boundedInt(p.x,-128,255) && boundedInt(p.y,-128,191);
const objectKinds = ['snow_bloom','river_stone','sun_seed'];
const buildings = ['house','well','market','ruins'];
const buildingIdValid = (id: unknown): id is string => typeof id === 'string' &&
  /^[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(id);
const settlementValid = (s: Settlement) => !!s && s.version === 1 &&
  typeof s.name === 'string' && s.name.length > 0 && s.name.length <= 120 &&
  ['hamlet','village','town'].includes(s.kind) &&
  Array.isArray(s.buildings) && s.buildings.length <= 32 &&
  s.buildings.every(b => pointValid(b) && buildings.includes(b.kind) && (b.id === undefined || buildingIdValid(b.id))) &&
  Array.isArray(s.paths) && s.paths.length <= 48 && s.paths.every(pointValid);
const civilizationValid = (p: Civilization) =>
  (p.request_id === undefined || (typeof p.request_id === 'string' &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(p.request_id))) &&
  (p.region === null || idValid(p.region)) &&
  (p.settlement === null || (p.region !== null && settlementValid(p.settlement))) &&
  Array.isArray(p.objects) && p.objects.length <= 128 &&
  p.objects.every(o => pointValid(o) && idValid(o.id) && objectKinds.includes(o.kind)) &&
  Array.isArray(p.inventory) && p.inventory.length <= objectKinds.length &&
  p.inventory.every(o => !!o && objectKinds.includes(o.kind) && boundedInt(o.count,1,1000));

const dreamText = (t: unknown, length: number): t is string =>
  typeof t === 'string' && t.length > 0 && t.length <= length && !/[\p{Cc}\p{Cf}]/u.test(t);
function combatValid(p: DreamCombatState) {
  return p.total===10 && boundedInt(p.hp,1,6) && boundedInt(p.kills,0,10) &&
    (p.kills<10 ? p.phase==='fight' : p.phase==='treasure'||p.phase==='claimed') &&
    (p.loadout===undefined ? p.trail===undefined && !combatEvents.slice(6).includes(p.event ?? '') :
      !!p.loadout && combatWeapons.includes(p.loadout.weapon) && boundedInt(p.loadout.ammo,0,12) &&
      boundedInt(p.loadout.reserve,0,72) && typeof p.loadout.reloading==='boolean' &&
      typeof p.loadout.guarding==='boolean' && Array.isArray(p.trail) && p.trail.length<=12 &&
      p.trail.every(pointValid) && (!p.trail.length || p.loadout.weapon==='photon')) &&
    (p.training===undefined || (!!p.loadout &&
      (p.training==='active' ? p.phase==='fight' :
       (p.training==='ready'||p.training==='complete') && p.phase==='claimed'))) &&
    pointValid(p.chest) && Array.isArray(p.enemies) && p.enemies.length===10-p.kills &&
    p.enemies.every(e=>pointValid(e)&&boundedInt(e.id,1,10)&&boundedInt(e.hp,1,2)&&(p.loadout?guardPoses.includes(e.pose!):e.pose===undefined)) &&
    new Set(p.enemies.map(e=>e.id)).size===p.enemies.length &&
    (p.event==null||combatEvents.includes(p.event)) &&
    (p.seq===undefined||boundedInt(p.seq,0,Number.MAX_SAFE_INTEGER)) &&
    (p.message===undefined||dreamText(p.message,150));
}
const dreamId = (id: DreamSiteId) => dreamSiteIds.includes(id);
const dreamValid = (p: DreamState) => {
  if (!dreamText(p.title,96) || !Array.isArray(p.legend) || p.legend.length !== 3 ||
      !p.legend.every(t => dreamText(t,360)) || !pointValid(p.portal) ||
      typeof p.open !== 'boolean' || typeof p.done !== 'boolean' || (p.done && !p.open) ||
      (p.resolved !== undefined && typeof p.resolved !== 'boolean') ||
      !Array.isArray(p.clues) || p.clues.length > 3 ||
      !p.clues.every(c => c && dreamId(c.id) && dreamText(c.rune,48) && dreamText(c.line,300)) ||
      new Set(p.clues.map(c => c.id)).size !== p.clues.length ||
      (p.message !== undefined && !dreamText(p.message,360))) return false;
  if (p.inside === false) return p.area === undefined && p.castle === undefined && p.exit === undefined &&
    p.door === undefined && p.finale === undefined && p.sites === undefined;
  if (p.inside !== true || !pointValid(p.area) || p.area.width !== 64 || p.area.height !== 64 ||
      !fits(p.area, infiniteMax) || !outsideCore(p.area) ||
      !Array.isArray(p.sites) || p.sites.length !== 3) return false;
  if (p.castle !== undefined && (!p.castle || p.castle.version !== 1 || !castleStyles.includes(p.castle.style)
      || Object.keys(p.castle).length !== 2)) return false;
  const local = (pt: Point) => pointValid(pt) && fits({...pt, width: 1, height: 1},
    {minX: p.area.x, minY: p.area.y, width: 64, height: 64});
  return local(p.exit) && local(p.door) && dreamText(p.door.name,96) && local(p.finale) &&
    p.sites.every(site => local(site) && dreamId(site.id) && dreamText(site.name,96) &&
      ['grove','cave','chapel','courtyard'].includes(site.kind) &&
      site.actor && dreamText(site.actor.name,96) && ['ghost','fairy','animal'].includes(site.actor.kind)) &&
    new Set(p.sites.map(s => s.id)).size === 3;
};

export function parsePacket(value: unknown): Response | null {
  if (typeof value !== 'string') return null;
  try {
    const packet: Response = JSON.parse(value);
    if (!packet || typeof packet !== 'object') return null;
    switch (packet.type) {
      case 'dream': return dreamValid(packet) ? packet : null;
      case 'dream_combat': return combatValid(packet) ? packet : null;
      case 'dream_combat_idle': return Object.keys(packet).length===1 ? packet : null;
      case 'dream_hint': return dreamText(packet.text,480) &&
        (packet.source === undefined || packet.source === 'gemma' || packet.source === 'fallback') ? packet : null;
      case 'civilization_building':
        return idValid(packet.region) && buildingIdValid(packet.building_id) &&
          typeof packet.label === 'string' && packet.label.length > 0 && packet.label.length <= 32 &&
          typeof packet.text === 'string' && packet.text.length > 0 && packet.text.length <= 160 ? packet : null;
      case 'civilization': return civilizationValid(packet) ? packet : null;
      case 'region': return regionValid(packet.region) ? packet : null;
      case 'overview': return Array.isArray(packet.regions) && packet.regions.length <= 128 &&
        packet.regions.every(overviewValid) ? packet : null;
      case 'players': return Array.isArray(packet.players) ? packet : null;
      case 'chat':
        return typeof packet.text === 'string' && typeof packet.nickname === 'string' ? packet : null;
      case 'quest': return boundedInt(packet.stage, 0, 3) ? packet : null;
      case 'error': return typeof packet.code === 'string' ? packet : null;
      case 'welcome': {
        const { world } = packet;
        return Array.isArray(packet.players) && typeof packet.selfId === 'string' &&
          (packet.resumeToken === undefined || typeof packet.resumeToken === 'string') &&
          (packet.dreamCombat === undefined || typeof packet.dreamCombat === 'boolean') &&
          (packet.combatEngine === undefined || (packet.dreamCombat === true && packet.combatEngine === true)) &&
          (packet.combatTraining === undefined || (packet.combatEngine === true && packet.combatTraining === true)) &&
          (packet.questStage === undefined || boundedInt(packet.questStage, 0, 3)) && world &&
          boundedInt(world.width, 1, 100) &&
          boundedInt(world.height, 1, 100) && boundedInt(world.tileSize, 1, 40) && tilesValid(world) &&
          (world.genesis === undefined || (!!world.genesis &&
            boundedInt(world.genesis.width, world.width, 128) &&
            boundedInt(world.genesis.height, world.height, 128))) &&
          (world.evolution === undefined || typeof world.evolution === 'boolean') &&
          (world.gateway === undefined || (world.evolution && !!world.gateway &&
            boundedInt(world.gateway.x, 0, 127) && boundedInt(world.gateway.y, 0, 127))) &&
          (world.infinite === undefined || (!!world.evolution && infiniteValid(world.infinite))) &&
          (world.gateways === undefined || (!!world.infinite && gatewaysValid(world.gateways, world.infinite))) &&
          world.mayor && world.sign && world.spawn ? packet : null;
      }
    }
  } catch { /* A malformed response must not break the UI. */ }
  return null;
}
