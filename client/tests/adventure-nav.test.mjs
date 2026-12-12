import test from 'node:test';
import assert from 'node:assert/strict';
import { bearing, relativeAngle, directDistance, facingName, dreamAdventure, recommendedTarget,
         knownWalk, nextStep } from '../src/adventure-nav.ts';

const packet=(patch={})=>({
  type:'dream',title:'Hrad',inside:true,area:{x:-48,y:-64,width:64,height:64},
  portal:{x:13,y:10},exit:{x:-35,y:-38},open:false,done:false,clues:[],
  door:{x:-42,y:-40,name:'Brána věže'},finale:{x:-42,y:-53},
  sites:[
    {id:'south',x:-40,y:-39,name:'Nádvoří',actor:{name:'Luna',kind:'fairy'}},
    {id:'west',x:-46,y:-40,name:'Kaple',actor:{name:'Noc',kind:'ghost'}},
    {id:'east',x:-37,y:-40,name:'Břeh',actor:{name:'Voda',kind:'animal'}}],
  ...patch});
test('bearing stays correct across signed coordinates, rotation and the 0/360 seam',()=>{
  const at={x:-10,y:-8}, e={x:-7,y:-8},n={x:-10,y:-12};
  assert.equal(bearing(at,n),0);
  assert.equal(bearing(at,e),Math.PI/2);
  assert.equal(relativeAngle(bearing(at,e),Math.PI/2),0);
  assert.equal(facingName(relativeAngle(bearing(at,n),Math.PI/2)),'Vlevo');
  assert.equal(facingName(relativeAngle(0,Math.PI)),'Za tebou');
  assert.ok(Math.abs(relativeAngle(.01,2*Math.PI-.01)-.02)<1e-10);
  assert.equal(directDistance(at,{x:-7,y:-12}),1.25);
});
test('private waypoint projection never copies puzzle solution; hides finale before opening',()=>{
  const first=dreamAdventure(packet({order:['west','east','south']}));
  assert.equal(first.found,0);
  assert.equal(first.targets.some(t=>t.id==='finale'),false);
  assert.ok(!JSON.stringify(first).includes('order'));
  const two=dreamAdventure(packet({clues:[{id:'east',rune:'Hidden-1'},{id:'south',line:'Hidden-2'}]}));
  assert.equal(two.found,2);
  assert.equal(recommendedTarget(two,{x:-37,y:-40}).id,'site:west');
  assert.equal(two.targets.filter(t=>t.kind==='witness'&&t.status==='found').length,2);
  assert.ok(!JSON.stringify(two).includes('Hidden-'));
  const opened=dreamAdventure(packet({open:true,done:true}));
  assert.ok(opened.targets.some(t=>t.id==='finale'));
  assert.equal(recommendedTarget(opened).id,'exit');
});
test('route only uses received walkable tiles and avoids the locked gate',()=>{
  const bounds={x:-5,y:-3,width:5,height:4};
  const source={...bounds,tiles:['.....','..#..','.....','.....']};
  const gate={kind:'gate',status:'locked',id:'gate',x:-4,y:-2};
  const graph=knownWalk({bounds,targets:[gate]},[source]);
  assert.equal(graph.cells[graph.ix(gate.x,gate.y)],2);
  // From left flank to the right, direct east hits wall/gate. Turn north.
  assert.deepEqual(nextStep(graph,{x:-5,y:-2},{x:-1,y:-2}),{x:-5,y:-3});
  const fog=knownWalk({bounds,targets:[]},[{...bounds,width:1,tiles:['.','.','.','.']}]);
  assert.equal(nextStep(fog,{x:-5,y:-2},{x:-1,y:-2}),undefined);
  assert.equal(knownWalk({bounds:{...bounds,width:100,height:100},targets:[]},[]),undefined);
});
