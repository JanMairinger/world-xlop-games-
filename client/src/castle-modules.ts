/**
 * Deterministic kit for Dream Engine's first castle footprint.
 * A tile owns its modules, so the existing chunk cache also owns their meshes.
 * This module is presentation only: never invent a walkable or blocked tile.
 */

export type CastleStyle = 'citadel' | 'spire' | 'bastion';
export type CastleMaterial = 'stone' | 'timber' | 'roof' | 'path' | 'mystic' | 'gravel' | 'crest';
export type CastleLayout = {
  x: number; y: number; style: CastleStyle; open: boolean;
  // Optional absolute platform level for a future footprint using the same kit.
  datum?: number;
};

export interface CastleEmit {
  box(x: number, z: number, width: number, depth: number, top: number, material: CastleMaterial,
      topMaterial?: CastleMaterial, base?: number): void;
  // Optional peaked cap. The stepped fallback produces the same legal clearance.
  roof?(x: number, z: number, width: number, depth: number, base: number, peak: number,
        material: 'roof' | 'stone'): void;
}

type Style = {
  curtain: number; tower: number; cornerPeak: number;
  gatehouse: number; hall: number; keep: number; ridge: number; cap: 'roof' | 'stone';
};

const styles: Record<CastleStyle, Style> = {
  citadel: { curtain: 3.6, tower: 7.15, cornerPeak: 9.0, gatehouse: 5.3, hall: 2.8, keep: 7.4, ridge: 2.1, cap: 'roof' },
  spire:   { curtain: 3.9, tower: 8.6, cornerPeak: 11.6, gatehouse: 6.0, hall: 3.0, keep: 8.3, ridge: 3.4, cap: 'roof' },
  bastion: { curtain: 4.0, tower: 6.4, cornerPeak: 7.05, gatehouse: 5.4, hall: 2.65, keep: 7.1, ridge: 1.15, cap: 'stone' },
};

export const CASTLE_MAX_STRUCTURE_HEIGHT = 11.75;
const wall = { west: 16, east: 47, north: 10, south: 38 };
const keep = { west: 22, east: 41, north: 12, south: 22 };
const inRange = (x: number, min: number, max: number) => x >= min && x <= max;

function cap(emit: CastleEmit, x: number, z: number, span: number,
             base: number, peak: number, material: 'roof' | 'stone') {
  if (emit.roof) {
    emit.roof(x,z,span,span,base,peak,material);
  } else {
    const lift = peak - base;
    emit.box(x,z,span,span,base+lift*.28,material,material,base);
    emit.box(x,z,span*.7,span*.7,base+lift*.6,material,material,base+lift*.28);
    emit.box(x,z,span*.39,span*.39,peak,material,material,base+lift*.6);
  }
}

// A different paving rhythm distinguishes the courtyard from the approach and
// the great hall. Keep the original route visually legible over both surfaces.
export function castlePaving(x: number, z: number, layout: CastleLayout): 'path' | 'gravel' | 'crest' | undefined {
  const lx = x-layout.x, lz = z-layout.y;
  if (inRange(lx,keep.west,keep.east) && inRange(lz,keep.north,keep.south)) {
    if ((lx===31 || lx===32) && (lz===14 || lz===15)) return 'crest';
    return (lx+lz)%2 ? 'path' : 'gravel';
  }
  if (inRange(lx,wall.west+3,wall.east-3) && inRange(lz,30,wall.south-1)) {
    if (lx===31 && lz===33) return 'crest';
    if (Math.abs(lx-31)===3 || lz===33) return 'path';
    return (lx-31)**2<=4 ? 'path' : 'gravel';
  }
}

/**
 * Emit modules seated on the authoritative floor. Ground-level volumes are
 * restricted to already-impassable masonry, except the server's closed gate.
 * In particular, the keep is a covered hall, not a blocking cube.
 * Returns whether at least one architectural module owns this tile.
 */
export function castleTile(emit: CastleEmit, x: number, z: number, floor: number,
                           tile: string, layout: CastleLayout): boolean {
  const lx = x-layout.x, lz = z-layout.y, cx = x+.5, cz = z+.5;
  if (!inRange(lx,wall.west,wall.east) || !inRange(lz,wall.north,wall.south)) return false;
  const s = styles[layout.style];
  const box = (u: number,v: number,w: number,d: number,top: number,mat: CastleMaterial,
               base = 0, surface = mat) => emit.box(cx+u,cz+v,w,d,floor+top,mat,surface,floor+base);

  if (lx===31 && lz===wall.south) {
    // Bridge the gate opening above head height, plus a recessed vault; its
    // flanking towers are independent modules anchored to their own tiles.
    box(0,0,1.02,1.32,s.gatehouse,'stone',2.45);
    // Stepped voussoirs form a pointed arch over both sides of the tunnel.
    // The stone frame is always higher than the retracted portcullis.
    for (const side of [-1,1]) {
      box(0,side*.69,.92,.19,2.66,'gravel',2.36);
      box(0,side*.71,.62,.18,2.91,'gravel',2.60);
      box(0,side*.73,.31,.16,3.17,'gravel',2.85);
    }
    box(0,.70,.57,.10,4.37,'crest',3.31);
    box(0,.71,.67,.10,4.45,'timber',4.33);
    const bottom = layout.open ? 2.1 : .03;
    const top = layout.open ? 2.45 : 2.18;
    for (const n of [-.32,-.16,0,.16,.32]) box(n,.31,.053,.085,top,'timber',bottom);
    box(0,.33,.79,.092,top,'roof',top-.12);
    if (!layout.open) box(0,.335,.8,.10,1.02,'roof',.86);
    return true;
  }

  const outer = lx===wall.west || lx===wall.east || lz===wall.north || lz===wall.south;
  const corner = (lx<=wall.west+2 || lx>=wall.east-2) && (lz<=wall.north+2 || lz>=wall.south-2);
  const gateTower = lz===wall.south && (lx===29 || lx===30 || lx===32 || lx===33);
  if (tile==='#' && (corner || gateTower)) {
    const height = gateTower ? s.gatehouse+.7 : s.tower;
    if (outer) {
      // Shorter masonry courses avoid stretching the same brick up a tower.
      const mid=height*.48;
      box(0,0,1,1,mid,'stone',0,'gravel');
      box(0,0,.98,.98,height,'stone',mid,'gravel');
      box(0,0,1.035,1.035,mid+.14,'gravel',mid-.05);
    } else box(0,0,1,1,height,'stone',0,'gravel');
    if (outer) {
      // Buttress and inset-looking slate slit sit outside the window wall,
      // but never at floor level beyond the already nonwalkable tile.
      const ax = lx===wall.west ? -.51 : lx===wall.east ? .51 : 0;
      const az = lz===wall.north ? -.51 : lz===wall.south ? .51 : 0;
      box(ax,az,ax ? .17 : .37,az ? .17 : .37,height+.22,'gravel',height-.14);
      box(ax*.99,az*.99,ax ? .035 : .16,az ? .035 : .16,height-.95,'roof',height-1.8);
    }
    if (lz===wall.south && (lx===29 || lx===33 || lx===17 || lx===46)) {
      box(0,.48,.73,.11,height-.19,'gravel',height-.39);
      box(0,.53,.49,.09,height-1.10,'crest',height-2.28);
      box(0,.55,.13,.12,height-2.52,'timber',height-2.75);
    }
    if (gateTower && (lx===30 || lx===32)) {
      const inner=lx===30 ? .36 : -.36;
      box(inner,.51,.22,.21,2.46,'gravel',.01);
      box(inner,.51,.29,.26,.23,'stone',.01,'gravel');
      box(inner,.51,.30,.23,2.51,'stone',2.29,'gravel');
    }
    const cornerAnchor = corner && (lx===wall.west+1 || lx===wall.east-1) &&
      (lz===wall.north+1 || lz===wall.south-1);
    const gateAnchor = gateTower && (lx===29 || lx===33);
    if (cornerAnchor || gateAnchor) {
      const span = cornerAnchor ? 3.16 : 1.92;
      const offsetX = gateAnchor ? (lx===29 ? .4 : -.4) : 0;
      const plinth = height+.16;
      box(offsetX,0,span,span,plinth,'stone',height-.02,'gravel');
      if (s.cap==='stone') {
        for (const u of [-.64,.64]) for (const v of [-.64,.64]) {
          box(offsetX+u*span/1.6,v*span/1.6,.38,.38,height+.63,'stone',plinth);
        }
      } else {
        cap(emit,cx+offsetX,cz,span*.95,floor+plinth,
            floor+(cornerAnchor ? s.cornerPeak : height+(layout.style==='spire' ? 1.9 : 1.48)),
            'roof');
      }
    }
    return true;
  }

  if (tile==='#' && outer) {
    box(0,0,1,1,s.curtain*.53,'stone');
    box(0,0,1,1,s.curtain,'stone',s.curtain*.53);
    const horizontal = lz===wall.north || lz===wall.south;
    const exterior = lz===wall.south || lx===wall.east ? .38 : -.38;
    box(horizontal ? 0 : exterior,horizontal ? exterior : 0,
        horizontal ? 1.03 : .25,horizontal ? .25 : 1.03,
        s.curtain+.14,'gravel',s.curtain-.12);
    if ((lx+lz)%3!==1) {
      box(horizontal ? 0 : exterior,horizontal ? exterior : 0,
          horizontal ? .57 : .27,horizontal ? .27 : .57,
          s.curtain+.65,'stone',s.curtain+.12);
    }
    // Inner north wall faces the hall. The focal wall behind the finale
    // should read as a room, not as the unadorned back of the curtain.
    if (lz===wall.north && inRange(lx,22,41)) {
      box(0,.49,1.02,.16,.51,'gravel',.31);
      box(0,.47,1.02,.11,2.52,'gravel',2.40);
      if (lx%4===0) {
        box(0,.53,.73,.11,2.33,'crest',.82);
        box(0,.54,.91,.12,2.40,'timber',2.28);
      } else if (lx%4===2) {
        box(0,.46,.22,.21,2.39,'gravel',.51);
        box(0,.49,.35,.24,.68,'stone',.38,'gravel');
      }
    }
    if ((horizontal? lx : lz)%5===0) {
      // Raised stone pilaster and plinth give the long curtain a readable rhythm.
      box(horizontal?0:exterior,horizontal?exterior:0,
          horizontal?.32:.29,horizontal?.29:.32,s.curtain-.23,'gravel',0);
      box(horizontal?0:exterior,horizontal?exterior:0,
          horizontal?.45:.31,horizontal?.31:.45,.35,'stone',0,'gravel');
    }
    return true;
  }

  if (inRange(lx,keep.west,keep.east) && inRange(lz,keep.north,keep.south)) {
    const gable = Math.min(lx-keep.west,keep.east-lx)/9;
    const facade = lz===keep.south || lz===keep.north || lx===keep.west || lx===keep.east;
    const gableSide = lz===keep.north || lz===keep.south;
    const roofTop = s.keep+s.ridge*gable;
    if (tile==='#') {
      // The A1 generated screen retains its passages, acting as the
      // lower facade wherever it was already a wall.
      box(0,0,1,1,s.hall+.15,'stone',0,'gravel');
    } else {
      box(0,0,1,1,s.hall+.19,'timber',s.hall-.05);
    }
    if (lz===keep.south && (lx===26 || lx===31 || lx===36)) {
      box(0,.52,.52,.08,s.hall+2.01,'crest',s.hall+.56);
      box(0,.52,.64,.12,s.hall+2.10,'timber',s.hall+1.98);
    }
    if (inRange(lx,keep.west+1,keep.east-1) && (lz===15 || lz===19)) {
      box(0,0,1.02,.18,s.hall-.04,'timber',s.hall-.23);
    }
    if (facade) {
      const v = gableSide ? (lz===keep.south ? .38 : -.38) : 0;
      const u = gableSide ? 0 : (lx===keep.east ? .38 : -.38);
      box(u,v,gableSide ? 1 : .24,gableSide ? .24 : 1,
          roofTop-.19,'stone',s.hall);
      if ((lx+lz)%3===0) {
        box(u*1.35,v*1.35,gableSide ? .22 : .055,gableSide ? .055 : .22,
            s.keep-.57,'roof',s.keep-1.54);
        if ((lx+lz)%6===0) box(u*1.43,v*1.43,gableSide ? .102 : .028,gableSide ? .028 : .102,
                              s.keep-.80,'path',s.keep-1.37);
      }
    }
    box(0,0,facade ? 1.04 : 1,facade ? 1.04 : 1,
        roofTop,s.cap,roofTop-.28);
    return true;
  }

  // Lower inner defenses deliberately don't dominate the skyline or
  // visually change the location of their existing gaps.
  if (tile==='#' && (lz===22 || lz===29)) {
    box(0,0,1,1,1.8,'stone',0,'gravel');
    return true;
  }
  return false;
}

/**
 * Low-cost distant view for when a receiver has the castle manifest but
 * not the detailed chunks. Draw as a separate distance-limited batch.
 * Its surfaces are inset slightly from the detailed modules to avoid
 * Z-fighting. Never includes a floor or collision.
 */
export function castleSkyline(emit: CastleEmit, layout: CastleLayout): void {
  const s = styles[layout.style], datum = layout.datum ?? 3.24;
  const x = layout.x, z = layout.y;
  const box = (u: number,v: number,w: number,d: number,top: number,mat: CastleMaterial,
               base = 0, surface = mat) => emit.box(x+u,z+v,w,d,datum+top,mat,surface,datum+base);
  // A low-detail stone foundation anchors the far walls to the hill;
  // it cannot supply ground, collisions, or any tile to the player.
  box(32,24.5,31.4,28.1,-.04,'gravel',-datum,'gravel');
  box(32,10.5,31.8,.87,s.curtain,'stone');
  for (const u of [16.5,47.5]) box(u,24.5,.87,27.8,s.curtain,'stone');
  box(23.5,38.5,14.8,.87,s.curtain,'stone');
  box(40,38.5,15.8,.87,s.curtain,'stone');
  box(31.5,38.5,.97,.85,s.gatehouse,'stone',2.45);
  for (const u of [17.5,46.5]) for (const v of [11.5,37.5]) {
    box(u,v,2.88,2.88,s.tower,'stone',0,'gravel');
    const crest = s.tower+.14;
    box(u,v,3,3,crest,'gravel',s.tower);
    if (s.cap==='roof') cap(emit,x+u,z+v,2.92,datum+crest,datum+s.cornerPeak,s.cap);
    else for (const a of [-1,1]) for (const b of [-1,1]) {
      box(u+a,v+b,.38,.38,s.tower+.55,'stone',crest);
    }
  }
  for (const u of [29.9,33.1]) {
    const crest = s.gatehouse+.84;
    box(u,38.5,1.74,1.55,crest,'stone');
    if (s.cap==='roof') cap(emit,x+u,z+38.5,1.75,datum+crest,
                            datum+s.gatehouse+(layout.style==='spire' ? 2.45 : 2.04),s.cap);
  }
  // [22,42) × [12,23) high keep mass; roof built in thick steps at LOD.
  box(32,17.5,19.73,10.73,s.keep-.17,'stone',s.hall+.05);
  let base = s.keep-.19;
  for (const [proportion,inset] of [[0,0],[.38,4],[.73,7],[1,9]] as const) {
    const top = s.keep+s.ridge*proportion-.08;
    box(32,17.5,19.83-inset*2,10.82,top,s.cap,base);
    base = top-.08;
  }
}
