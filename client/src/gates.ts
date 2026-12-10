import type { Point, World } from './protocol';

export type Gate = Point & { dx: number; dy: number; toX: number; toY: number; returning: boolean; road: string };

export function gateArrow(gate: Gate) {
  return gate.dx === -1 ? '←' : gate.dx === 1 ? '→' : gate.dy === -1 ? '↑' : '↓';
}

export function gateDirection(gate: Gate) {
  return gate.dx === -1 ? 'doleva' : gate.dx === 1 ? 'doprava' : gate.dy === -1 ? 'nahoru' : 'dolů';
}

export function gateText(gate: Gate) {
  return `X ${gate.x} / Y ${gate.y}, krok ${gateDirection(gate)}`;
}

export function worldGates(world: World | undefined): Gate[] {
  if (!world) return [];
  const gates = (world.gateways ?? []).map(g => ({
    ...g, returning: false,
    road: g.dx === -1 ? 'Západní brána' : g.dx === 1 ? 'Východní brána'
      : g.dy === -1 ? 'Severní brána' : 'Jižní brána',
  }));
  if (world.genesis) {
    gates.push({ x: world.width - 1, y: 11, dx: 1, dy: 0, toX: world.width, toY: 11,
      returning: false, road: 'Brána Gemma Village' });
  }
  // The existing Evolution gateway skips the immutable boundary tile x=63.
  if (world.evolution && world.gateway) {
    const {x, y} = world.gateway;
    gates.push({ x, y, dx: 1, dy: 0, toX: x + 2, toY: y, returning: false, road: 'Brána mezi staršími kraji' });
  }
  return gates.flatMap(g => [g, {
    x: g.toX, y: g.toY, dx: -g.dx, dy: -g.dy,
    toX: g.x, toY: g.y, returning: true, road: g.road,
  }]);
}

export function nearbyGate(world: World | undefined, point: Point | undefined): Gate | undefined {
  if (!point) return undefined;
  const {x, y} = point;
  let best: Gate | undefined, nearest = 6;
  for (const g of worldGates(world)) {
    const distance = Math.abs(g.x - x) + Math.abs(g.y - y);
    const betweenNewAndOld = !world?.infinite ||
      (g.x >= 0 && g.x < 128 && g.y >= 0 && g.y < 64) ===
      (x >= 0 && x < 128 && y >= 0 && y < 64);
    // Opposite sides can lie only two tiles apart but are different paths.
    const betweenEvolutionAndGenesis = g.road !== 'Brána mezi staršími kraji' || (g.x >= 64) === (x >= 64);
    const betweenVillageAndGenesis = g.road !== 'Brána Gemma Village' ||
      (g.x < world!.width) === (x < world!.width);
    if (betweenNewAndOld && betweenEvolutionAndGenesis && betweenVillageAndGenesis && distance < nearest) {
      nearest = distance; best = g;
    }
  }
  return best;
}
