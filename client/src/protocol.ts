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
  id: string; tiles: string[]; name?: string; suggestedName?: string; discovered?: boolean; regionId?: string; biome?: Biome; landmark?: TerrainLandmark; version?: number;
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
export type QuestStage = 0 | 1 | 2 | 3;
export type Response =
  | { type: 'quest'; stage: QuestStage }
  | Civilization
  | BuildingInspection
  | { type: 'welcome'; world: World; selfId: string; resumeToken?: string; questStage?: QuestStage; players: Player[] }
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

export function parsePacket(value: unknown): Response | null {
  if (typeof value !== 'string') return null;
  try {
    const packet: Response = JSON.parse(value);
    if (!packet || typeof packet !== 'object') return null;
    switch (packet.type) {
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
