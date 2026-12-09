export type Point = { x: number; y: number };
export type ActorKind = 'human' | 'ai' | 'npc';
export type LifeState = 'exploring' | 'resting' | 'replying' | 'idle' | 'offline';
export type Player = Point & {
  id: string; nickname: string; kind?: ActorKind; avatar?: string;
  life_state?: LifeState; goal_label?: string | null; role?: 'mayor' | 'director' | 'companion';
};
export type GenesisBounds = { width: number; height: number };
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
  id: string; tiles: string[]; name?: string; suggestedName?: string; discovered?: boolean; regionId?: string; biome?: Biome; landmark?: TerrainLandmark;
};
export type World = {
  id: string; name: string; tileSize: number; width: number; height: number;
  tiles: string[]; spawn: Point; founded?: string; genesis?: GenesisBounds; evolution?: boolean; gateway?: Point;
  mayor: Point & { name: string; dialogue: string };
  sign: Point & { population: number; text: string };
};
export type Response =
  | { type: 'welcome'; world: World; selfId: string; resumeToken?: string; players: Player[] }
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
const extentValid = (r: Point & GenesisBounds) =>
  boundedInt(r.x, 0, 127) && boundedInt(r.y, 0, 127) &&
  boundedInt(r.width, 1, 128 - r.x) && boundedInt(r.height, 1, 128 - r.y);
const overviewValid = (r: OverviewRegion): r is OverviewRegion =>
  !!r && idValid(r.id) && extentValid(r) && labelValid(r.name) && biomeValid(r.biome) &&
  r.discovered === true && (r.version === undefined || boundedInt(r.version, 1, 2));
const regionValid = (r: Region | undefined): r is Region =>
  !!r && idValid(r.id) && extentValid(r) && tilesValid(r) && labelValid(r.name) &&
  labelValid(r.suggestedName) && biomeValid(r.biome) &&
  (r.regionId === undefined || (idValid(r.regionId) && r.width === 8 && r.height === 8 &&
    r.x >= 64 && r.x % 8 === 0 && r.y % 8 === 0)) &&
  (r.landmark === undefined || (!!r.landmark && Object.hasOwn(landmarkLabels, r.landmark.kind) &&
    boundedInt(r.landmark.x, r.x, r.x + r.width - 1) &&
    boundedInt(r.landmark.y, r.y, r.y + r.height - 1))) &&
  (r.discovered === undefined || typeof r.discovered === 'boolean');
export const regionFits = (r: Region, w: World): boolean => !!w.genesis &&
  (r.x >= w.width || r.y >= w.height) &&
  r.x + r.width <= w.genesis.width && r.y + r.height <= w.genesis.height;

export function parsePacket(value: unknown): Response | null {
  if (typeof value !== 'string') return null;
  try {
    const packet: Response = JSON.parse(value);
    if (!packet || typeof packet !== 'object') return null;
    switch (packet.type) {
      case 'region': return regionValid(packet.region) ? packet : null;
      case 'overview': return Array.isArray(packet.regions) && packet.regions.length <= 64 &&
        packet.regions.every(overviewValid) ? packet : null;
      case 'players': return Array.isArray(packet.players) ? packet : null;
      case 'chat':
        return typeof packet.text === 'string' && typeof packet.nickname === 'string' ? packet : null;
      case 'error': return typeof packet.code === 'string' ? packet : null;
      case 'welcome': {
        const { world } = packet;
        return Array.isArray(packet.players) && typeof packet.selfId === 'string' &&
          (packet.resumeToken === undefined || typeof packet.resumeToken === 'string') && world &&
          boundedInt(world.width, 1, 100) &&
          boundedInt(world.height, 1, 100) && boundedInt(world.tileSize, 1, 40) && tilesValid(world) &&
          (world.genesis === undefined || (!!world.genesis &&
            boundedInt(world.genesis.width, world.width, 128) &&
            boundedInt(world.genesis.height, world.height, 128))) &&
          (world.evolution === undefined || typeof world.evolution === 'boolean') &&
          (world.gateway === undefined || (world.evolution && !!world.gateway &&
            boundedInt(world.gateway.x, 0, 127) && boundedInt(world.gateway.y, 0, 127))) &&
          world.mayor && world.sign && world.spawn ? packet : null;
      }
    }
  } catch { /* A malformed response must not break the UI. */ }
  return null;
}
