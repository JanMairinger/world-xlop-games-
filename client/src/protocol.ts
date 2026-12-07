export type Point = { x: number; y: number };
export type ActorKind = 'human' | 'ai' | 'npc';
export type LifeState = 'exploring' | 'resting' | 'replying' | 'idle' | 'offline';
export type Player = Point & {
  id: string; nickname: string; kind?: ActorKind; avatar?: string;
  life_state?: LifeState; goal_label?: string | null; role?: 'mayor' | 'director' | 'companion';
};
export type World = {
  id: string; name: string; tileSize: number; width: number; height: number;
  tiles: string[]; spawn: Point; founded?: string;
  mayor: Point & { name: string; dialogue: string };
  sign: Point & { population: number; text: string };
};
export type Response =
  | { type: 'welcome'; world: World; selfId: string; resumeToken?: string; players: Player[] }
  | { type: 'players'; players: Player[] }
  | { type: 'chat'; playerId: string; nickname: string; text: string; kind?: ActorKind }
  | { type: 'error'; code: string; message: string };

export function parsePacket(value: unknown): Response | null {
  if (typeof value !== 'string') return null;
  try {
    const packet: Response = JSON.parse(value);
    if (!packet || typeof packet !== 'object') return null;
    switch (packet.type) {
      case 'players': return Array.isArray(packet.players) ? packet : null;
      case 'chat':
        return typeof packet.text === 'string' && typeof packet.nickname === 'string' ? packet : null;
      case 'error': return typeof packet.code === 'string' ? packet : null;
      case 'welcome': {
        const { world } = packet;
        return Array.isArray(packet.players) && typeof packet.selfId === 'string' &&
          (packet.resumeToken === undefined || typeof packet.resumeToken === 'string') && world &&
          Array.isArray(world.tiles) && world.width > 0 && world.width <= 100 &&
          world.height > 0 && world.height <= 100 && world.tileSize > 0 && world.tileSize <= 40 &&
          world.mayor && world.sign && world.spawn ? packet : null;
      }
    }
  } catch { /* A malformed response must not break the UI. */ }
  return null;
}
