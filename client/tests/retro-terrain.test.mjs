import test from 'node:test';
import assert from 'node:assert/strict';
import { chunkOf, nearbyChunks, RetroTerrain, MAX_GPU_CHUNKS } from '../src/retro-terrain.ts';

const world = {width:2,height:2,tiles:['.=','T#']};
const region = (x,y,attrs={}) => ({id:`${x}:${y}`,x,y,width:8,height:8,tiles:Array(8).fill('=.......'),...attrs});

test('out-of-order signed packets never synthesize tiles; removal restores unknown edges', () => {
  const view = new RetroTerrain(world);
  view.set(region(-16,0,{biome:'forest'}));
  assert.equal(view.sample(-1,0), undefined);
  assert.equal(view.sample(-16,0).biome, 'forest');
  assert.equal(chunkOf(-1,-1), '-1:-1');
  const next = region(-8,0,{biome:'snow'});
  assert.ok(view.set(next).includes('-2:0')); // adjacent mesh loses fog edge
  assert.equal(view.sample(-1,0).tile,'.');
  assert.ok(view.remove(next.id).includes('-2:0')); // edge returns
  assert.equal(view.sample(-1,0), undefined);
  assert.equal(view.sample(1,1).tile, '#');
  assert.equal(view.sample(-16,0).tile, '=');
  view.clear();
  assert.equal(view.sample(-16,0), undefined);
  assert.equal(view.sample(1,1).village, true);
});

test('name/discovery updates do not rebuild geometry, real biome/tile/landmark changes do', () => {
  const view = new RetroTerrain(world);
  const a = region(8,0,{landmark:{x:10,y:1,kind:'oasis'}});
  view.set(a);
  assert.equal(view.sample(10,1).landmark.kind,'oasis');
  assert.equal(view.sample(10,2).landmark,undefined);
  assert.deepEqual(view.set({...a, tiles:[...a.tiles], name:'Kraj', discovered:true}),[]);
  assert.notEqual(view.set({...a,biome:'desert'}).length,0);
  assert.notEqual(view.set({...a,biome:'desert',tiles:a.tiles.map(row => row.replace('=','~'))}).length,0);
  assert.equal(view.sample(8,0).tile,'~');
  assert.notEqual(view.set({...a,landmark:undefined}).length,0);
  assert.equal(view.sample(10,1).landmark,undefined);
});

test('frustum/distance shortlist is local, bounded and stable at signed seams even with steep pitch', () => {
  const view = new RetroTerrain(world);
  for (let y=-64;y<64;y+=8) for (let x=-64;x<64;x+=8) {
    if (y || x) view.set(region(x,y));
  }
  for (const pitch of [-1.48,0,1.48]) {
    const visible = nearbyChunks(view,{x:-1,y:-1},0,pitch,27,1280/720);
    assert.ok(visible.length <= MAX_GPU_CHUNKS);
    assert.ok(visible.some(v => v.key === '-1:-1'));
    assert.ok(visible.some(v => v.key === '-1:-2'));
    assert.ok(!visible.some(v => v.key === '7:7'));
    if (!pitch) assert.ok(!visible.some(v => v.key === '-1:2')); // behind camera
  }
});

test('authoritative height seams, continuous eye height and legacy zero', () => {
  const view = new RetroTerrain(world);
  view.set(region(-16,0,{heights:Array(8).fill('11111112')}));
  view.set(region(-8,0,{heights:Array(8).fill('33333333')}));
  assert.equal(view.elevation(-9,2),.72);
  assert.ok(Math.abs(view.elevation(-8.5,2)-.9)<1e-8);
  assert.ok(Math.abs(view.elevation(-8,2)-1.08)<1e-8);
  assert.equal(view.elevation(1,1),0);
  assert.ok(view.set(region(-8,0,{heights:Array(8).fill('22222222')})).includes('-2:0'));
  assert.equal(view.elevation(-8.5,2),.72);
});
