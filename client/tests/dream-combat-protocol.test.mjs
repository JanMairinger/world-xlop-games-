import test from 'node:test';
import assert from 'node:assert/strict';
import {parsePacket} from '../src/protocol.ts';

const active={type:'dream_combat',phase:'fight',hp:6,kills:0,total:10,
  enemies:Array.from({length:10},(_,i)=>({id:i+1,x:i-85,y:-30,hp:2})),
  chest:{x:-64,y:-52},event:null,seq:0};
const parse=obj=>parsePacket(JSON.stringify(obj));
test('private combat frames require a bounded outcome and exact enemy roster',()=>{
  assert.deepEqual(parse(active),active);
  assert.equal(parse({...active,hp:7}),null);
  assert.equal(parse({...active,phase:'treasure'}),null);
  assert.equal(parse({...active,seq:-1}),null);
  assert.equal(parse({...active,chest:{x:-500,y:0}}),null);
  assert.equal(parse({...active,enemies:Array(10).fill(active.enemies[0])}),null);
  assert.equal(parse({...active,kills:6}),null);
  assert.equal(parse({...active,event:'unknown'}),null);
});
test('reward state and leaving combat keep the legacy frames independent',()=>{
  const finished={...active,phase:'claimed',enemies:[],kills:10,event:'claim',seq:26};
  assert.deepEqual(parse(finished),finished);
  assert.deepEqual(parse({type:'dream_combat_idle'}),{type:'dream_combat_idle'});
  assert.equal(parse({type:'dream_combat_idle',session:'unexpected'}),null);
  assert.deepEqual(parse({type:'players',players:[]}),{type:'players',players:[]});
});

test('engine caps photon paths, known poses and ammunition independently of legacy combat', () => {
  const frame={type:'dream_combat',phase:'fight',total:10,kills:9,hp:6,
    enemies:[{id:7,x:0,y:0,hp:2,pose:'windup'}],chest:{x:-2,y:4},event:'blocked',seq:2,
    trail:[{x:0,y:0}],loadout:{weapon:'photon',ammo:11,reserve:60,reloading:false,guarding:false}};
  const parse=p=>parsePacket(JSON.stringify(p));
  assert.deepEqual(parse(frame),frame);
  assert.equal(parse({...frame,trail:Array(13).fill({x:0,y:0})}),null);
  assert.equal(parse({...frame,loadout:{...frame.loadout,ammo:13}}),null);
  assert.equal(parse({...frame,loadout:{...frame.loadout,weapon:'auto'}}),null);
  assert.equal(parse({...frame,enemies:[{...frame.enemies[0],pose:'forged'}]}),null);
});

test('only opt-in completed profiles may receive the ready arena offer', () => {
  const claimed={type:'dream_combat',phase:'claimed',total:10,kills:10,hp:6,
    enemies:[],chest:{x:-2,y:4},training:'ready',
    trail:[],loadout:{weapon:'sword',ammo:12,reserve:72,reloading:false,guarding:false}};
  const parse=p=>parsePacket(JSON.stringify(p));
  assert.deepEqual(parse(claimed),claimed);
  assert.equal(parse({...claimed,training:'active'}),null);
  assert.equal(parse({...claimed,training:'other'}),null);
  assert.equal(parse({...claimed,loadout:undefined,trail:undefined}),null);
});
