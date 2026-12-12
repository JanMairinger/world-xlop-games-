import test from 'node:test';
import assert from 'node:assert/strict';
import {
  CASTLE_MAX_STRUCTURE_HEIGHT, castlePaving, castleSkyline, castleTile,
} from '../src/castle-modules.ts';

const layout = {x:-96,y:64,style:'citadel',open:false};
const floor = 3.24;

function collect() {
  const calls = [];
  const emit = {
    box(x,z,w,d,top,material,surface,base) {
      calls.push({type:'box',x,z,w,d,top,material,surface,base});
    },
    roof(x,z,w,d,base,top,material) {
      calls.push({type:'roof',x,z,w,d,top,material,base});
    },
  };
  return [emit,calls];
}

function modules(l,x,z,tile,base=floor,roof=true) {
  const [emit, calls] = collect();
  if (!roof) delete emit.roof;
  const handled = castleTile(emit,l.x+x,l.y+z,base,tile,l);
  return [handled,calls];
}

test('main gateway retracts instead of visually sealing a traversable portal', () => {
  const [closed, panes] = modules(layout,31,38,'=');
  const [opened, clear] = modules({...layout,open:true},31,38,'=');
  assert.ok(closed && opened);
  assert.ok(panes.some(p => p.material==='timber' && p.base < floor+.1));
  assert.ok(clear.some(p => p.material==='timber' && p.base >= floor+2.09));
  assert.ok(clear.every(p => p.base >= floor+2.09));
});

test('the hall has a real visible ceiling but its existing ground passages stay usable', () => {
  for (const [x,z] of [[22,12],[30,22],[33,18],[41,19]]) {
    const [owns,calls] = modules(layout,x,z,'=');
    assert.ok(owns && calls.length>=2);
    assert.ok(calls.every(p => p.base >= floor+2.59));
  }
  const [onWall,columns] = modules(layout,28,22,'#');
  assert.ok(onWall);
  assert.ok(columns.some(p => p.material==='stone' && p.base===floor));
  assert.equal(castlePaving(layout.x+31,layout.y+35,layout),'path');
  assert.equal(castlePaving(layout.x+25,layout.y+35,layout),'gravel');
  assert.equal(castlePaving(layout.x+31,layout.y+53,layout),undefined);
});

test('architecture retains signed coordinates, scale and distinct capped silhouettes', () => {
  const variants = ['citadel','spire','bastion'].map(style => {
    const [owned,calls] = modules({...layout,style},17,11,'#');
    assert.ok(owned && calls.length>0);
    assert.ok(calls.every(p => Math.abs(p.x-(layout.x+17.5))<1.3 && Math.abs(p.z-(layout.y+11.5))<1.3));
    assert.ok(calls.every(p => p.base >= floor && p.top > p.base &&
                              p.top <= floor+CASTLE_MAX_STRUCTURE_HEIGHT));
    return Math.max(...calls.map(q => q.top));
  });
  assert.equal(new Set(variants).size,3);
  assert.ok(variants[1]>variants[0] && variants[0]>variants[2]);

  const [_,fallback] = modules(layout,17,11,'#',floor,false);
  assert.ok(fallback.length < 8 && fallback.every(p => p.type==='box'));
  assert.deepEqual(modules(layout,7,30,'#'),[false,[]]);
});

test('distant silhouette remains bounded and does not fabricate a gate floor', () => {
  for (const style of ['citadel','spire','bastion']) {
    const [emit,calls] = collect();
    castleSkyline(emit,{...layout,style});
    assert.ok(calls.length<=40);
    const [foundation,...architecture] = calls;
    assert.equal(foundation.material,'gravel');
    assert.ok(foundation.base>=0 && foundation.top<floor);
    assert.ok(architecture.every(p => p.base>=floor && p.top>p.base && p.top<=floor+CASTLE_MAX_STRUCTURE_HEIGHT));
    const gate = layout.x+31.5, approach = layout.y+38.5;
    const atGate = architecture.filter(p => Math.abs(p.x-gate)<p.w*.5 && Math.abs(p.z-approach)<p.d*.5);
    assert.ok(atGate.length>0 && atGate.every(p => p.base>=floor+2.45));
  }
});

test('chunk-owned detail stays bounded even in the heaviest castle section', () => {
  for (const style of ['citadel','spire','bastion']) {
    const config = {...layout,style};
    for (let z=8; z<40; z+=8) for (let x=16; x<48; x+=8) {
      const [emit,calls] = collect();
      for (let dz=0;dz<8;dz++) for (let dx=0;dx<8;dx++) {
        const lx=x+dx,lz=z+dz;
        const wall = lx===16 || lx===47 || lz===10 || lz===38 || lz===22 || lz===29 ||
                     ((lx<=18 || lx>=45) && (lz<=12 || lz>=36));
        castleTile(emit,config.x+lx,config.y+lz,floor,wall?'#':'.',config);
      }
      assert.ok(calls.length<=192, JSON.stringify({style,x,z,count:calls.length}));
      assert.ok(calls.every(p => p.w>0 && p.d>0 && p.top>p.base));
    }
  }
});

test('detail kit gives the gateway, courtyard and hall relief without filling the route', () => {
  for (const style of ['citadel','spire','bastion']) {
    const config={...layout,style,open:true};
    const [,gate]=modules(config,31,38,'=');
    assert.ok(gate.some(m=>m.material==='crest'&&m.z>config.y+39));
    assert.ok(gate.filter(m=>m.material==='gravel').length>=6);
    assert.ok(gate.every(m=>m.base>=floor+2.09));
    const [,jamb]=modules(config,30,38,'#');
    assert.ok(jamb.some(m=>m.material==='gravel'&&m.base<floor+.05));
    const [,hall]=modules(config,31,19,'=');
    assert.ok(hall.some(m=>m.material==='timber'&&m.d===.18&&m.base>floor+2.4));
    assert.ok(hall.every(m=>m.base>floor+2.4));
    const [,facade]=modules(config,31,22,'=');
    assert.ok(facade.some(m=>m.material==='crest'));
    assert.equal(castlePaving(config.x+31,config.y+33,config),'crest');
    assert.equal(castlePaving(config.x+31,config.y+15,config),'crest');
    const [,inner]=modules(config,28,10,'#');
    assert.ok(inner.some(m=>m.material==='crest'&&m.z>config.y+11));
  }
});
