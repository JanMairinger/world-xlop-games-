import type { Biome, Point, Region, TerrainLandmark, World } from './protocol';

export const CHUNK = 8;
export const MAX_GPU_CHUNKS = 32;
export const UPLOADS_PER_FRAME = 2;
export const RELIEF_UNIT = .36;
export type ChunkPoint = { x: number; y: number; key: string };
type Slice = Point & Pick<Region, 'width' | 'height' | 'tiles' | 'heights' | 'biome' | 'landmark'>;

export function chunkKey(x: number, y: number) { return x + ':' + y; }
export function chunkOf(x: number, y: number) {
  return chunkKey(Math.floor(x / CHUNK), Math.floor(y / CHUNK));
}
function chunkCoverage(s: Slice, margin = 0) {
  const keys: string[] = [];
  for (let y = Math.floor((s.y-margin)/CHUNK); y <= Math.floor((s.y+s.height-1+margin)/CHUNK); y++) {
    for (let x = Math.floor((s.x-margin)/CHUNK); x <= Math.floor((s.x+s.width-1+margin)/CHUNK); x++) {
      keys.push(chunkKey(x,y));
    }
  }
  return keys;
}
function contains(s: Slice, x: number, y: number) {
  return x >= s.x && y >= s.y && x < s.x+s.width && y < s.y+s.height;
}
export class RetroTerrain {
  private slices = new Map<string, Slice>();
  private index = new Map<string, Map<string, Slice>>();
  private village: Slice;
  constructor(world: World) {
    this.village = { x:0, y:0, width:world.width, height:world.height, tiles:world.tiles };
    this.insert('', this.village);
  }
  private insert(id: string, region: Slice) {
    this.slices.set(id, region);
    for (const key of chunkCoverage(region)) {
      let members = this.index.get(key);
      if (!members) this.index.set(key, members = new Map());
      members.set(id, region);
    }
  }
  remove(id: string) {
    const old = this.slices.get(id);
    if (!old || !id) return [];
    this.slices.delete(id);
    for (const key of chunkCoverage(old)) {
      const members = this.index.get(key)!;
      members.delete(id);
      if (!members.size) this.index.delete(key);
    }
    return chunkCoverage(old,1);
  }
  set(region: Region) {
    const old = this.slices.get(region.id);
    // Name/discovery updates can repeat on every visit; they don't change mesh.
    if (old && old.x === region.x && old.y === region.y && old.width === region.width &&
        old.height === region.height && old.biome === region.biome &&
        old.heights?.join() === region.heights?.join() &&
        old.landmark?.kind === region.landmark?.kind && old.landmark?.x === region.landmark?.x &&
        old.landmark?.y === region.landmark?.y && old.tiles.every((row,i) => row === region.tiles[i])) return [];
    const dirty = this.remove(region.id);
    this.insert(region.id,region);
    return [...new Set([...dirty,...chunkCoverage(region,1)])];
  }
  clear() {
    this.index.clear(); this.slices.clear(); this.insert('', this.village);
  }
  hasChunk(key: string) { return this.index.has(key); }
  sample(x: number, y: number, key = chunkOf(x,y)):
      { tile: string; relief: number; raised: boolean; biome?: Biome; landmark?: TerrainLandmark; village: boolean } | undefined {
    const members = this.index.get(key);
    if (!members) return undefined;
    for (const s of members.values()) {
      if (contains(s,x,y)) return {
        tile:s.tiles[y-s.y][x-s.x], biome:s.biome, village:s === this.village,
        raised:!!s.heights, relief:(s.heights ? +s.heights[y-s.y][x-s.x] : 0)*RELIEF_UNIT,
        landmark: s.landmark?.x === x && s.landmark.y === y ? s.landmark : undefined,
      };
    }
  }

  // Camera position uses tile centres as integer coordinates. The walk clock
  // only supplies acknowledged steps; blend their authoritative floor samples.
  elevation(x: number,y: number) {
    const bx = Math.floor(x), by = Math.floor(y), dx=x-bx, dy=y-by;
    const known = this.sample(Math.round(x),Math.round(y))?.relief ?? 0;
    const at = (u: number,v: number) => this.sample(u,v)?.relief ?? known;
    if (!dx && !dy) return at(bx,by);
    if (!dy) return at(bx,by)*(1-dx)+at(bx+1,by)*dx;
    if (!dx) return at(bx,by)*(1-dy)+at(bx,by+1)*dy;
    const top = at(bx,by)*(1-dx)+at(bx+1,by)*dx;
    const bottom = at(bx,by+1)*(1-dx)+at(bx+1,by+1)*dx;
    return top*(1-dy)+bottom*dy;
  }

}

// Test a conservative sphere against depth and side planes. It accounts for
// pitch, includes the camera chunk, and is independent of exploration size.
export function nearbyChunks(terrain: RetroTerrain, position: Point, heading: number, pitch: number,
                             far: number, aspect: number, tall = false, eyeHeight = .71): ChunkPoint[] {
  const ox = position.x+.5, oy = position.y+.5;
  const sin = Math.sin(heading), cos = Math.cos(heading);
  const tilt = Math.sin(pitch), level = Math.cos(pitch);
  const radius = tall ? 16 : 6, slope = aspect / 1.47;
  const side = radius * Math.hypot(1, slope);
  const candidates: (ChunkPoint & { distance: number })[] = [];
  for (let y = Math.floor((oy-far)/CHUNK); y <= Math.floor((oy+far)/CHUNK); y++) {
    for (let x = Math.floor((ox-far)/CHUNK); x <= Math.floor((ox+far)/CHUNK); x++) {
      const key = chunkKey(x,y);
      if (!terrain.hasChunk(key)) continue;
      const dx = (x+.5)*CHUNK-ox, dy = (y+.5)*CHUNK-oy;
      const distance = dx*dx + dy*dy;
      if (distance > (far+radius)**2) continue;
      const depth = (dx*sin-dy*cos)*level + (tall ? 14-eyeHeight : .25)*tilt;
      if (depth < -radius || depth > far+radius || Math.abs(dx*cos+dy*sin) > depth*slope+side) continue;
      candidates.push({x,y,key,distance});
    }
  }
  return candidates.sort((a,b) => a.distance-b.distance).slice(0,MAX_GPU_CHUNKS);
}
