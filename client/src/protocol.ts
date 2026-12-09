export type Point = { x: number; y: number };
export type ActorKind = 'human' | 'ai' | 'npc';
export type LifeState = 'exploring' | 'resting' | 'replying' | 'idle' | 'offline';
export type Player = Point & {
  id: string; nickname: string; kind?: ActorKind; avatar?: string;
  life_state?: LifeState; goal_label?: string | null; role?: 'mayor' | 'director' | 'companion';
};
export type GenesisBounds = { width: number; height: number };
export type Region = Point & GenesisBounds & {
  id: string; tiles: string[]; name?: string; suggestedName?: string; discovered?: boolean;
};
export type World = {
  id: string; name: string; tileSize: number; width: number; height: number;
  tiles: string[]; spawn: Point; founded?: string; genesis?: GenesisBounds;
  mayor: Point & { name: string; dialogue: string };
  sign: Point & { population: number; text: string };
};
export type Response =
  | { type: 'welcome'; world: World; selfId: string; resumeToken?: string; players: Player[] }
  | { type: 'players'; players: Player[] }
  | { type: 'region'; region: Region }
  | { type: 'chat'; playerId: string; nickname: string; text: string; kind?: ActorKind }
  | { type: 'error'; code: string; message: string };

const boundedInt = (n: unknown, min: number, max: number) =>
  typeof n === 'number' && Number.isInteger(n) && n >= min && n <= max;
const tilesValid = (map: { width: number; height: number; tiles: string[] }) =>
  Array.isArray(map.tiles) && map.tiles.length === map.height && map.tiles.every(row =>
    typeof row === 'string' && row.length === map.width && /^[.#T~=]+$/.test(row));
const regionValid = (r: Region | undefined): r is Region =>
  !!r && typeof r.id === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(r.id) &&
  boundedInt(r.x, 0, 99) && boundedInt(r.y, 0, 99) &&
  boundedInt(r.width, 1, 100 - r.x) && boundedInt(r.height, 1, 100 - r.y) && tilesValid(r) &&
  [r.name, r.suggestedName].every(label => label === undefined ||
    (typeof label === 'string' && label.length <= 120)) &&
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
            boundedInt(world.genesis.width, world.width, 100) &&
            boundedInt(world.genesis.height, world.height, 100))) &&
          world.mayor && world.sign && world.spawn ? packet : null;
      }
    }
  } catch { /* A malformed response must not break the UI. */ }
  return null;
}
