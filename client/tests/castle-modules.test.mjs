import test from 'node:test';
import assert from 'node:assert/strict';
import {
  CASTLE_MAX_STRUCTURE_HEIGHT, CASTLE_OPEN_GATE_CLEARANCE,
  castlePaving, castleSkyline, castleTile,
} from '../src/castle-modules.ts';

const layout = {x:-96,y:64,style:'citadel',open:false};
const floor = 3.24;
const styles = ['citadel','spire','bastion'];

function collect(withFaces=true) {
  const calls = [];
  const emit = {
    box(x,z,w,d,top,material,surface,base) {
      calls.push({type:'box',x,z,w,d,top,material,surface,base,weight:5});
    },
  };
  if (withFaces) emit.face=(a,b,c,d,material,light=1)=>{
    const points=[a,b,c,d];
    calls.push({type:'face',points,top:Math.max(...points.map(p=>p[1])),
      base:Math.min(...points.map(p=>p[1])),material,light,weight:1});
  };
  return [emit,calls];
}

function modules(l,x,z,tile,base=floor,faces=true) {
  const [emit,calls]=collect(faces);
  const handled=castleTile(emit,l.x+x,l.y+z,base,tile,l);
  return [handled,calls];
}

test('round, conical towers keep distinct variants and signed positions', ()=>{
  const tops=styles.map(style=>{
    const [owns,calls]=modules({...layout,style},17,11,'#');
    assert.ok(owns);
    const conical=calls.filter(p=>p.material==='royalRoof' && p.type==='face' &&
      p.points[2].every((v,i)=>v===p.points[3][i]));
    assert.equal(conical.length,12);
    const circle = calls.filter(p=>p.material==='royalStone'&&p.type==='face').slice(0,12);
    assert.equal(circle.length,12);
    const pts=circle.map(p=>p.points[0]);
    const cx=layout.x+17.5, cz=layout.y+11.5;
    for (const [x,y,z] of pts) {
      assert.ok(Math.abs(Math.hypot(x-cx,z-cz)-1.49)<1e-8);
      assert.ok(y>=floor+2.7 && y<floor+3);
    }
    assert.ok(calls.every(p=>p.base>=floor&&p.top<=floor+CASTLE_MAX_STRUCTURE_HEIGHT));
    return Math.max(...calls.map(q=>q.top));
  });
  assert.equal(new Set(tops).size,3);
  assert.ok(tops[1]>tops[0]&&tops[0]>tops[2]);
  assert.deepEqual(modules(layout,7,30,'#'),[false,[]]);
});

test('the pointed gateway keeps a clear, retractable portcullis', ()=>{
  for (const style of styles) for (const faces of [true,false]) {
    const config={...layout,style};
    const [closed,panes]=modules(config,31,38,'=',floor,faces);
    const [opened,clear]=modules({...config,open:true},31,38,'=',floor,faces);
    assert.ok(closed&&opened);
    assert.ok(panes.some(p=>p.material==='timber'&&p.base<floor+.1));
    assert.ok(clear.some(p=>p.material==='timber'&&p.base>=floor+CASTLE_OPEN_GATE_CLEARANCE));
    assert.ok(clear.every(p=>p.base>=floor+CASTLE_OPEN_GATE_CLEARANCE));
    assert.ok(clear.some(p=>p.material==='royalBanner'));
    if (faces) {
      const arch=clear.filter(p=>p.type==='face'&&p.material==='royalStone');
      assert.ok(arch.some(p=>p.points.some(([x,y])=>x===layout.x+31.5&&y===floor+3.32)));
    } else assert.ok(clear.every(p=>p.type==='box'));
  }
});

test('paved courtyard, cathedral windows and reachable great hall', ()=>{
  for (const style of styles) for (const faces of [true,false]) {
    const config={...layout,style,open:true};
    for (const [x,z] of [[22,12],[30,22],[31,19],[33,18],[41,19]]) {
      const [owns,calls]=modules(config,x,z,'=',floor,faces);
      assert.ok(owns&&calls.length>=2);
      assert.ok(calls.every(p=>p.base>=floor+2.49));
    }
    const [atWall,columns]=modules(config,28,22,'#',floor,faces);
    assert.ok(atWall&&columns.some(p=>p.material==='royalStone'&&p.base===floor));
    const [,facade]=modules(config,31,22,'=',floor,faces);
    assert.ok(facade.some(p=>p.material==='royalGlass')&&facade.some(p=>p.material==='royalBanner'));
    const [,jamb]=modules(config,30,38,'#',floor,faces);
    assert.ok(jamb.some(p=>p.material==='royalFlame'));
    assert.equal(castlePaving(config.x+31,config.y+35,config),'royalPaving');
    assert.equal(castlePaving(config.x+31,config.y+33,config),'crest');
    assert.equal(castlePaving(config.x+25,config.y+35,config),'gravel');
    assert.equal(castlePaving(config.x+31,config.y+53,config),undefined);
  }
});

test('distant silhouette remains bounded and does not fabricate a gate floor', ()=>{
  for (const style of styles) for (const faces of [true,false]) {
    const [emit,calls]=collect(faces);
    castleSkyline(emit,{...layout,datum:floor,style});
    assert.ok(calls.reduce((sum,p)=>sum+p.weight,0)<=320);
    const [foundation,...architecture]=calls;
    assert.equal(foundation.material,'gravel');
    assert.ok(foundation.base>=0&&foundation.top<floor);
    assert.ok(architecture.every(p=>p.base>=floor&&p.top>=p.base&&p.top<=floor+CASTLE_MAX_STRUCTURE_HEIGHT));
    const gx=layout.x+31.5, gz=layout.y+38.5;
    const atGate=architecture.filter(p=>p.type==='box'&&Math.abs(p.x-gx)<p.w/2&&Math.abs(p.z-gz)<p.d/2);
    assert.ok(atGate.length>0&&atGate.every(p=>p.base>=floor+2.38));
    assert.ok(architecture.some(p=>p.top>=floor+15.5));
  }
});

test('8×8 tile-owned geometry has a hard quad budget across all alignments', ()=>{
  for (const style of styles) {
    const config={...layout,style};
    let max=0;
    for (let z=3;z<39;z++) for (let x=9;x<48;x++) {
      const [emit,calls]=collect();
      for (let dz=0;dz<8;dz++) for (let dx=0;dx<8;dx++) {
        const lx=x+dx,lz=z+dz;
        const wall=lx===16||lx===47||lz===10||lz===38||lz===22||lz===29||
          ((lx<=18||lx>=45)&&(lz<=12||lz>=36));
        castleTile(emit,config.x+lx,config.y+lz,floor,wall?'#':'.',config);
      }
      const quads=calls.reduce((sum,p)=>sum+p.weight,0);
      max=Math.max(max,quads);
      assert.ok(calls.every(p=>p.type==='face'?p.points.every(q=>q.every(Number.isFinite)):p.w>0&&p.d>0&&p.top>p.base));
    }
    assert.ok(max<=710,`${style} worst chunk ${max} quads`);
  }
});
