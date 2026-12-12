import test from 'node:test';
import assert from 'node:assert/strict';
import {royalRoad,oldApproach} from '../src/royal-road.ts';

test('royal paving forms one reversible scenic lane without redefining the old grid',()=>{
  const has=(x,z)=>royalRoad(x,z,-96,-64);
  const x=-65,z=-8, start=[x,z],goal=[x,-26];
  const open=[start],seen=new Set([start.join()]);
  while(open.length) {
    const [a,b]=open.pop();
    for(const [u,v] of [[a+1,b],[a-1,b],[a,b+1],[a,b-1]]) {
      const key=[u,v].join();
      if(has(u,v)&&!seen.has(key)){seen.add(key);open.push([u,v]);}
    }
  }
  assert.ok(seen.has(goal.join()));
  assert.ok([...seen].some(p=>+p.split(',')[0]<=x-8));
  assert.ok(has(x,z)&&has(x,z-2)&&!has(x,z-5));
  assert.equal(oldApproach(x,z-5,-96,-64),true);
  assert.equal(has(x+64,z-5),false);
});
