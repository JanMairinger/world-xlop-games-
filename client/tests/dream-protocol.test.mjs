import test from 'node:test';
import assert from 'node:assert/strict';
import { parsePacket } from '../src/protocol.ts';

const parse = packet => parsePacket(JSON.stringify(packet));
const site = (id, x, y, kind) => ({id, x, y, kind:'courtyard', name:'Místo', actor:{name:'Průvodce',kind}});
const outside = {type:'dream',title:'Křišťálový palác',legend:['Za horou…', 'V chodbě…', 'V pokoji…'],
  portal:{x:13,y:10},inside:false,open:false,done:false,clues:[]};
const inside = {...outside,inside:true,area:{x:-64,y:-64,width:64,height:64},exit:{x:-33,y:-8},
  sites:[site('west',-54,-36,'ghost'),site('east',-11,-36,'fairy'),site('south',-33,-16,'animal')],
  door:{x:-33,y:-26,name:'Brána'},finale:{x:-30,y:-46}};

test('dream state uses signed planet coordinates and keeps private state scoped to its packet', () => {
  assert.deepEqual(parse(outside), outside);
  assert.deepEqual(parse({...inside,resolved:true}), {...inside,resolved:true});
  assert.equal(parse({...outside,sites:inside.sites}), null);
  assert.equal(parse({...inside,area:{...inside.area,x:-160}}),null);
  assert.equal(parse({...inside,area:{...inside.area,width:65}}),null);
  assert.equal(parse({...inside,sites:[inside.sites[0],...inside.sites.slice(0,2)]}),null);
  assert.equal(parse({...inside,sites:[{...inside.sites[0],actor:{name:'A',kind:'dragon'}},...inside.sites.slice(1)]}),null);
  assert.equal(parse({...inside,finale:{x:0,y:-16}}), null);
  assert.equal(parse({...inside,done:true}), null);
});

test('dream accepts at most one bounded clue per role and a single bounded hint', () => {
  const clue={id:'west',rune:'Řeka',line:'První při odlivu.'};
  assert.ok(parse({...inside,clues:[clue]}));
  assert.equal(parse({...inside,clues:[clue,clue]}),null);
  assert.equal(parse({...inside,clues:[{...clue,line:'a'.repeat(301)}]}),null);
  assert.equal(parse({...inside,legend:['A\u0000','B','C']}),null);
  assert.deepEqual(parse({type:'dream_hint',text:'Hledej u studny.',source:'fallback'}),
    {type:'dream_hint',text:'Hledej u studny.',source:'fallback'});
  assert.equal(parse({type:'dream_hint',text:'x'.repeat(481)}), null);
});

test('castle manifests and relief accept only bounded versioned inputs', () => {
  const castle = {version:1,style:'spire'};
  assert.deepEqual(parse({...inside,castle})?.castle,castle);
  assert.equal(parse({...inside,castle:{...castle,style:'arbitrary'}}),null);
  assert.equal(parse({...inside,castle:{...castle,height:1000}}),null);
  assert.equal(parse({...outside,castle}),null);
  const region = {type:'region',region:{id:'dream0',regionId:'dream',version:3,x:-64,y:-64,
    width:8,height:8,tiles:Array(8).fill('........'),heights:Array(8).fill('01234569')}};
  assert.ok(parsePacket(JSON.stringify(region)));
  assert.equal(parsePacket(JSON.stringify({...region,region:{...region.region,heights:Array(8).fill('123XX567')}})),null);
  assert.equal(parsePacket(JSON.stringify({...region,region:{...region.region,heights:Array(7).fill('01234569')}})),null);
});
