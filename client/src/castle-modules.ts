/**
 * Tile-owned architectural modules for Dream's bounded 3D castle footprint.
 * Geometry is presentation only; the original server tile and gate state
 * still decide every legal step. Large spans use ground-free overhangs.
 */
export type CastleStyle = 'citadel' | 'spire' | 'bastion';
export type CastleMaterial = 'stone' | 'timber' | 'roof' | 'path' | 'mystic' | 'gravel' | 'crest'
  | 'royalStone' | 'royalTrim' | 'royalRoof' | 'royalBanner' | 'royalGlass' | 'royalFlame' | 'royalPaving';
export type CastleLayout = { x: number; y: number; style: CastleStyle; open: boolean; datum?: number };
export type CastlePoint = readonly [number, number, number];

export interface CastleEmit {
  box(x: number, z: number, width: number, depth: number, top: number, material: CastleMaterial,
      topMaterial?: CastleMaterial, base?: number): void;
  roof?(x: number, z: number, width: number, depth: number, base: number, peak: number,
        material: 'roof' | 'stone'): void;
  face?(a: CastlePoint, b: CastlePoint, c: CastlePoint, d: CastlePoint, material: CastleMaterial, light?: number): void;
}

type Style = { curtain: number; tower: number; roof: number; gate: number; hall: number; palace: number; spire: number };
const styles: Record<CastleStyle, Style> = {
  citadel: { curtain: 3.85, tower: 7.65, roof: 3.05, gate: 6.5, hall: 2.85, palace: 9.2, spire: 22.8 },
  spire:   { curtain: 3.95, tower: 8.55, roof: 3.65, gate: 7.0, hall: 3.0,  palace: 10.1, spire: 24.8 },
  bastion: { curtain: 4.25, tower: 7.25, roof: 2.10, gate: 6.3, hall: 2.75, palace: 8.6, spire: 21.3 },
};

export const CASTLE_MAX_STRUCTURE_HEIGHT = 25.1;
export const CASTLE_OPEN_GATE_CLEARANCE = 2.12;
const wall = { west: 16, east: 47, north: 10, south: 38 };
const keep = { west: 22, east: 41, north: 12, south: 22 };
const inRange = (x: number, min: number, max: number) => x >= min && x <= max;

function ring(emit: CastleEmit, x: number, z: number, low: number, high: number,
              r0: number, r1: number, material: CastleMaterial, facets: 8 | 12) {
  if (!emit.face) {
    const radius = r1 > 0 ? Math.min(r0,r1) : r0*.74;
    emit.box(x,z,2*radius,2*radius,high,material,material,low);
    return;
  }
  for (let i=0; i<facets; i++) {
    // At twelve facets this places a flat panel dead south for heraldry.
    const a=2*Math.PI*(i+.5)/facets, b=2*Math.PI*(i+1.5)/facets;
    const ax=Math.cos(a), az=Math.sin(a), bx=Math.cos(b), bz=Math.sin(b);
    const p0: CastlePoint=[x+ax*r0,low,z+az*r0], p1: CastlePoint=[x+bx*r0,low,z+bz*r0];
    const p2: CastlePoint=[x+bx*r1,high,z+bz*r1], p3: CastlePoint=[x+ax*r1,high,z+az*r1];
    let light=.8+.15*(az+bz)/2-.07*(ax+bx)/2;
    if (r1===0) light+=.08;
    emit.face(p0,p1,p2,p3,material,light);
  }
}

function turret(emit: CastleEmit, x: number,z: number, floor: number, bottom: number,
                shaft: number, peak: number, radius: number, distant = false) {
  const n=distant ? 8 : 12;
  const y = (y: number) => floor+y;
  if (distant) {
    ring(emit,x,z,y(bottom),y(shaft+.05),radius*.94,radius*.98,'royalStone',n);
    ring(emit,x,z,y(shaft),y(shaft+.28),radius*.98,radius*1.13,'royalTrim',n);
    ring(emit,x,z,y(shaft+.28),y(peak),radius*1.13,0,'royalRoof',n);
    return;
  }
  const split = bottom+(shaft-bottom)*.57;
  ring(emit,x,z,y(bottom),y(split),radius,radius*.97,'royalStone',n);
  ring(emit,x,z,y(split),y(shaft-.24),radius*.97,radius*.97,'royalStone',n);
  ring(emit,x,z,y(shaft-.24),y(shaft+.12),radius*.97,radius*1.11,'royalTrim',n);
  ring(emit,x,z,y(shaft+.12),y(shaft+.34),radius*1.11,radius*1.13,'royalTrim',n);
  ring(emit,x,z,y(shaft+.34),y(shaft+.82),radius*1.13,radius*.82,'royalRoof',n);
  ring(emit,x,z,y(shaft+.82),y(peak),radius*.82,0,'royalRoof',n);
  emit.box(x,z,.083,.086,y(peak+.26),'royalTrim','royalTrim',y(peak-.1));
}

function plate(emit: CastleEmit, x: number,z: number, y: number, width: number,height: number,
               material: CastleMaterial, light = 1) {
  if (emit.face) {
    // Same winding as the renderer's south-facing box wall.
    emit.face([x+width/2,y,z],[x-width/2,y,z],[x-width/2,y+height,z],[x+width/2,y+height,z],material,light);
  } else emit.box(x,z,width,.045,y+height,material,material,y);
}

function gothicWindow(emit: CastleEmit, x: number,z: number, y: number, width: number,height: number) {
  plate(emit,x,z,y,width,height*.68,'royalTrim',.99);
  if (emit.face) {
    const tip: CastlePoint=[x,y+height,z], a: CastlePoint=[x+width/2,y+height*.68,z], b: CastlePoint=[x-width/2,y+height*.68,z];
    emit.face(a,b,tip,tip,'royalTrim');
    plate(emit,x,z+.007,y+height*.065,width*.70,height*.58,'royalGlass');
    const peak: CastlePoint=[x,y+height*.87,z+.007];
    emit.face([x+width*.35,y+height*.645,z+.007],[x-width*.35,y+height*.645,z+.007],peak,peak,'royalGlass');
    plate(emit,x,z+.014,y+height*.065,width*.11,height*.64,'royalTrim',.87);
  } else plate(emit,x,z+.008,y+height*.065,width*.68,height*.57,'royalGlass');
}

function torch(emit: CastleEmit, x: number,z: number, y: number) {
  emit.box(x,z,.09,.13,y+.19,'timber','royalTrim',y-.08);
  if (!emit.face) {
    emit.box(x,z,.16,.13,y+.42,'royalFlame','royalFlame',y+.17);
    return;
  }
  plate(emit,x,z,y+.15,.23,.33,'royalFlame');
  emit.face([x,y+.15,z-.115],[x,y+.15,z+.115],[x,y+.48,z+.115],[x,y+.48,z-.115],'royalFlame');
}

/** Pointed arch framing the original one-tile passage. At no point does
 * raised masonry cross the path below the open portcullis. */
function arch(emit: CastleEmit,x: number,z: number,floor: number,top: number,depth: number, distant=false) {
  if (!emit.face) {
    emit.box(x,z,1.08,depth,floor+top,'royalStone','royalTrim',floor+2.66);
    emit.box(x,z+depth*.51,.75,.05,floor+2.86,'royalTrim','royalTrim',floor+2.56);
    return;
  }
  const edge=[[-.62,2.38],[-.50,2.70],[-.32,2.98],[0,3.32],[.32,2.98],[.50,2.70],[.62,2.38]];
  const n=z-depth/2, s=z+depth/2;
  for (let i=1;i<edge.length;i++) {
    const [a,y]=edge[i-1], [b,h]=edge[i], A=x+a,B=x+b;
    // Material around the shape, then the gold-grey trim and visible soffit.
    emit.face([B,floor+h,s],[A,floor+y,s],[A,floor+top,s],[B,floor+top,s],'royalStone');
    emit.face([A,floor+y,n],[B,floor+h,n],[B,floor+top,n],[A,floor+top,n],'royalStone',.69);
    if (!distant) {
      emit.face([A,floor+y,n],[B,floor+h,n],[B,floor+h,s],[A,floor+y,s],'royalTrim',.78);
      for (const w of [n-.013,s+.013]) {
        emit.face([B,floor+h,w],[A,floor+y,w],[A,floor+y+.2,w],[B,floor+h+.2,w],'royalTrim',.97);
      }
    }
  }
}

export function castlePaving(x: number, z: number, layout: CastleLayout): 'path' | 'gravel' | 'crest' | 'royalPaving' | undefined {
  const u=x-layout.x,v=z-layout.y;
  if (inRange(u,keep.west,keep.east) && inRange(v,keep.north,keep.south)) {
    if ((u===31 || u===32) && (v===14 || v===15)) return 'crest';
    return Math.abs(u-31)<=3 ? 'royalPaving' : 'gravel';
  }
  if (inRange(u,wall.west+3,wall.east-3) && inRange(v,30,wall.south-1)) {
    if (u===31 && v===33) return 'crest';
    return Math.abs(u-31)<=3 || v===33 ? 'royalPaving' : 'gravel';
  }
}

function wingEaves(u: number, s: Style) {
  return s.palace + (u<26 ? -.54 : u>38 ? -.45 : .15);
}

function gable(z: number) {
  // Continuous slope across authoritative, axis-aligned tile ownership.
  return Math.max(0,1-Math.abs(z-17.5)/5.5)*2.12;
}

export function castleTile(emit: CastleEmit, x: number, z: number, floor: number, tile: string, layout: CastleLayout): boolean {
  const u=x-layout.x,v=z-layout.y,cx=x+.5,cz=z+.5;
  if (!inRange(u,wall.west,wall.east) || !inRange(v,wall.north,wall.south)) return false;
  const s=styles[layout.style];
  const box=(a:number,b:number,w:number,d:number,lo:number,hi:number,m:CastleMaterial,upper=m) =>
    emit.box(cx+a,cz+b,w,d,floor+hi,m,upper,floor+lo);

  if (u===31 && v===38) {
    arch(emit,cx,cz,floor,s.gate,1.34);
    box(0,.64,1.04,.22,s.gate-.29,s.gate+.07,'royalTrim');
    plate(emit,cx,cz+.78,floor+3.68,.78,1.63,'royalBanner');
    gothicWindow(emit,cx,cz+.701,floor+5.33,.43,.63);
    const bottom=layout.open ? CASTLE_OPEN_GATE_CLEARANCE : .035;
    const top=layout.open ? 2.46 : 2.25;
    for (const n of [-.32,-.16,0,.16,.32]) box(n,.31,.053,.085,bottom,top,'timber');
    box(0,.33,.79,.092,top-.12,top,'royalTrim');
    if (!layout.open) box(0,.335,.8,.10,.86,1.02,'royalTrim');
    return true;
  }
  const corner=(u<=18 || u>=45) && (v<=12 || v>=36);
  const cornerCenter=(u===17 || u===46)&&(v===11||v===37);
  if (tile==='#'&&corner) {
    if (!cornerCenter) {
      // The low square plinth occupies only the old blocked footprint.
      box(0,0,1,1,0,2.88,'royalStone','royalTrim');
    } else {
      box(0,0,1,1,0,2.3,'royalStone','royalTrim');
      turret(emit,cx,cz,floor,2.79,s.tower,s.tower+s.roof,1.49);
      const front=cz+1.49*.97+.012;
      gothicWindow(emit,cx,front,floor+s.tower-1.76,.49,1.16);
      if (v===37) plate(emit,cx,front+.014,floor+s.tower-4.1,.69,1.76,'royalBanner');
    }
    return true;
  }
  if (tile==='#' && v===38 && inRange(u,29,33)) {
    box(0,0,1,1,0,s.gate-.12,'royalStone','royalTrim');
    if (u===29 || u===33) {
      const px=cx+(u===29?-.25:.25);
      turret(emit,px,cz+.22,floor,2.45,s.gate+.78,s.gate+.78+s.roof*.92,1.15);
      gothicWindow(emit,px,cz+1.342,floor+s.gate-.9,.43,1.15);
      plate(emit,px,cz+1.355,floor+s.gate-3.24,.72,1.9,'royalBanner');
    } else {
      const dx=u===30?.32:-.32;
      // Grounded corbel stays wholly within the blocked jamb's square.
      box(dx,.36,.25,.25,0,2.73,'royalTrim');
      box(dx,.35,.32,.28,0,.32,'royalStone','royalTrim');
      box(dx,.415,.32,.17,2.27,2.58,'royalTrim');
      torch(emit,cx+dx,cz+.55,floor+1.36);
    }
    return true;
  }
  const outer=u===16 || u===47 || v===10 || v===38;
  if (tile==='#' && outer) {
    const hz=v===10 || v===38, side=v===38 || u===47 ? 1 : -1;
    const a=hz ? 0 : .38*side,b=hz ? .38*side : 0;
    box(0,0,1,1,0,2.02,'royalStone');
    box(0,0,1,1,2.02,s.curtain,'royalStone');
    box(a,b,hz?1.005:.3,hz?.3:1.005,s.curtain-.20,s.curtain+.05,'royalTrim');
    if ((u+v)%2===0) box(a,b,hz?.72:.27,hz?.27:.72,s.curtain+.05,s.curtain+.69,'royalStone','royalTrim');
    if ((hz?u:v)%5===0) {
      const wide=hz ? .42 : .26, deep=hz ? .26 : .42;
      box(a,b,wide,deep,0,.81,'royalTrim');
      box(a,b,wide*.74,deep*.85,.81,2.22,'royalStone','royalTrim');
      box(a,b,wide*.58,deep*.7,2.22,s.curtain-.17,'royalTrim');
    }
    if (v===10&&inRange(u,22,41)&&u%4===0) {
      plate(emit,cx,cz+.515,floor+.68,.72,1.76,'royalBanner',.9);
      box(0,.515,1.01,.14,2.42,2.53,'royalTrim');
    }
    return true;
  }

  if (inRange(u,keep.west,keep.east) && inRange(v,keep.north,keep.south)) {
    const ceiling=s.hall;
    if (tile==='#') box(0,0,1,1,0,ceiling+.12,'royalStone','royalTrim');
    else if (emit.face) emit.face([x,floor+ceiling,z],[x,floor+ceiling,z+1],[x+1,floor+ceiling,z+1],[x+1,floor+ceiling,z],'timber',.65);
    else box(0,0,1,1,ceiling,ceiling+.18,'timber');
    if (v===15 || v===19) box(0,0,1,.18,ceiling-.23,ceiling+.05,'timber');
    const front=v===22,back=v===12,end=u===22 || u===41;
    const eave=wingEaves(u,s), h0=eave+gable(v), h1=eave+gable(v+1);
    if (front || back) {
      const side=front ? .39 : -.39;
      box(0,side,1,.22,ceiling,eave-.07,'royalStone');
      box(0,side,1.01,.28,ceiling+.32,ceiling+.51,'royalTrim');
      box(0,side,1.01,.30,eave-.27,eave+.09,'royalTrim');
      if (front) {
        const f=cz+.507;
        if (u%2) {
          gothicWindow(emit,cx,f,floor+ceiling+1.1,.74,2.42);
          if (u%4===1) gothicWindow(emit,cx,f,floor+eave-.99,.40,.73);
        } else {
          // A buttress/moulding, not a texture per isolated voxel.
          box(0,.50,.29,.30,ceiling+.51,eave-.26,'royalTrim');
        }
        if (u===31 || u===35 || u===27) {
          plate(emit,cx,cz+.665,floor+ceiling+.12,.63,1.69,'royalBanner');
          if (u!==31) torch(emit,cx+.35,cz+.61,floor+ceiling-.05);
        }
      }
    }
    if (end) box(u===22?-.38:.38,0,.24,1,ceiling,Math.min(h0,h1),'royalStone');
    if (emit.face) {
      emit.face([x,floor+h0,z],[x+1,floor+h0,z],[x+1,floor+h1,z+1],[x,floor+h1,z+1],'royalRoof',v>=17?.94:.77);
      if (end && Math.abs(h0-h1)>.001) {
        const a=u===22?x:x+1, B=floor+Math.min(h0,h1);
        emit.face([a,B,z],[a,B,z+1],[a,floor+h1,z+1],[a,floor+h0,z],'royalStone',.85);
      }
      if (u===25 || u===26 || u===38 || u===39) {
        const a=u===25 || u===38 ? x+1 : x;
        const other=wingEaves(u===25||u===38?u+1:u-1,s);
        if (other<eave) emit.face([a,floor+other+gable(v),z],[a,floor+other+gable(v+1),z+1],
          [a,floor+h1,z+1],[a,floor+h0,z],'royalTrim',.82);
      }
    } else box(0,0,1,1,Math.min(h0,h1)-.13,Math.max(h0,h1),'royalRoof');
    if (v===17&&(u===26 || u===31 || u===37)) {
      const center=u===31, start=eave+.24;
      const peak=s.spire-(center?0:5.41);
      turret(emit,cx,cz,floor,start,peak-(center?3.95:2.95),peak,center?1.66:1.12);
      gothicWindow(emit,cx,cz+(center?1.61:1.09)+.02,floor+peak-(center?6.24:4.63),.49,1.43);
      if (center) {
        const front=cz+1.67;
        plate(emit,cx,front,floor+peak-8.5,1.15,3.04,'royalBanner');
        gothicWindow(emit,cx,front,floor+start+1.66,.72,2.52);
      }
    }
    return true;
  }
  if (tile==='#' && (v===22 || v===29)) {
    box(0,0,1,1,0,1.67,'royalStone','royalTrim');
    return true;
  }
  return false;
}

/** Bounded, reduced-facet silhouette in absolute height; no collision or generated terrain. */
export function castleSkyline(emit: CastleEmit, layout: CastleLayout): void {
  const s=styles[layout.style],datum=layout.datum??3.24, x=layout.x,z=layout.y;
  const box=(u:number,v:number,w:number,d:number,lo:number,hi:number,m:CastleMaterial,upper=m) =>
    emit.box(x+u,z+v,w,d,datum+hi,m,upper,datum+lo);
  box(32,24.5,31.4,28.1,-datum,-.04,'gravel');
  box(32,10.5,31.8,.87,0,s.curtain,'royalStone','royalTrim');
  for (const i of [16.5,47.5]) box(i,24.5,.87,27.8,0,s.curtain,'royalStone','royalTrim');
  box(23.5,38.5,14.8,.87,0,s.curtain,'royalStone','royalTrim');
  box(40,38.5,15.8,.87,0,s.curtain,'royalStone','royalTrim');
  arch(emit,x+31.5,z+38.5,datum,s.gate,1.28,true);
  box(31.5,38.5,1.02,1.18,s.gate-.18,s.gate+.03,'royalTrim');
  for (const u of [17.5,46.5]) for (const v of [11.5,37.5]) {
    turret(emit,x+u,z+v,datum,0,s.tower-.06,s.tower+s.roof-.065,1.40,true);
  }
  for (const u of [29.25,33.75]) {
    const shaft=s.gate+.74;
    turret(emit,x+u,z+38.72,datum,2.45,shaft,shaft+s.roof*.92,1.07,true);
    box(u,38.49,1.65,.85,0,shaft-.89,'royalStone');
    plate(emit,x+u,z+39.76,datum+s.gate-3.24,.72,1.9,'royalBanner');
  }
  // Three gabled volumes: a commanding central palace and lower side wings.
  for (const [left,right,h] of [[22.06,26,s.palace-.56],[26,39,s.palace+.15],[39,41.94,s.palace-.55]] as const) {
    const n=z+12.05,south=z+22.95,m=z+17.5,a=x+left,b=x+right,Y=datum+h,K=Y+2.03;
    box((left+right)/2,17.5,right-left,10.83,s.hall+.05,h,'royalStone');
    if (emit.face) {
      emit.face([a,Y,n],[b,Y,n],[b,K,m],[a,K,m],'royalRoof',.77);
      emit.face([a,K,m],[b,K,m],[b,Y,south],[a,Y,south],'royalRoof',.98);
    } else box((left+right)/2,17.5,right-left,8.8,h,h+1.27,'royalRoof');
  }
  // The cathedral's illuminated windows read before the player receives
  // its detail chunks; all panes are in the same distant batch.
  for (const u of [27.9,32,36.1]) {
    gothicWindow(emit,x+u,z+22.94,datum+s.palace-3.7,u===32 ? 1.24 : .96,u===32 ? 3.2 : 2.64);
  }
  for (const u of [26.5,31.5,37.5]) {
    const central=u===31.5, peak=s.spire-(central?0:5.41)-.06;
    turret(emit,x+u,z+17.5,datum,s.palace+.37,peak-(central?3.95:2.95),peak,central?1.59:1.06,true);
  }
}
