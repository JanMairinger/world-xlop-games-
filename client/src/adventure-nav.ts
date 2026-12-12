import type { DreamCombatState, DreamState, Point, Region } from './protocol';

export type AdventureTarget = Point & {id:string; label:string; detail?:string; icon:string;
  kind:'witness'|'gate'|'entry'|'exit'|'finale'|'treasure'; status:'missing'|'found'|'locked'|'ready'|'complete'};
export type AdventureModel = {scope:string; title:string; stage:string; found:number; total:number;
  bounds?:Point & {width:number;height:number}; targets:AdventureTarget[]; recommended?:string};
export const MOB_ICON = {ghost:'☾',fairy:'✦',animal:'◆'} as const;
const ROLE = {ghost:'Duch',fairy:'Víla',animal:'Zvíře'} as const;
export const METRES_PER_TILE=.25;
const TAU=Math.PI*2;
const steps=[[0,-1],[1,0],[0,1],[-1,0]] as const;
const square=(a:Point,b:Point)=>(a.x-b.x)**2+(a.y-b.y)**2;
export const bearing=(from:Point,to:Point)=>Math.atan2(to.x-from.x,from.y-to.y);
export const relativeAngle=(value:number,heading:number)=>((value-heading+Math.PI)%TAU+TAU)%TAU-Math.PI;
export const reached=(from:Point,to:Point)=>Math.abs(from.x-to.x)+Math.abs(from.y-to.y)<=1;
export const directDistance=(from:Point,to:Point)=>Math.sqrt(square(from,to))*METRES_PER_TILE;
export function facingName(angle:number) {
  const d=relativeAngle(angle,0)*180/Math.PI;
  if (Math.abs(d)<23) return 'Vpřed';
  if (Math.abs(d)>157) return 'Za tebou';
  if (Math.abs(d)>112) return d<0 ? 'Vlevo vzadu' : 'Vpravo vzadu';
  if (Math.abs(d)>67) return d<0 ? 'Vlevo' : 'Vpravo';
  return d<0 ? 'Vlevo vpřed' : 'Vpravo vpřed';
}

export function dreamAdventure(dream?:DreamState,combat?:DreamCombatState): AdventureModel | undefined {
  if (!dream) return undefined;
  const core={title:dream.title, found:dream.clues.length,total:3};
  if (!dream.inside) return {...core,scope:'dream:village',stage:'Vstup do Snění u vesnické cedule.',
    targets:[{...dream.portal,id:'entry',label:'Vstup do Snění',detail:'Cedule v Gemma Village',icon:'◇',kind:'entry',status:'ready'}],
    recommended:'entry'};
  const clues = new Set(dream.clues.map(clue=>clue.id));
  const targets:AdventureTarget[]=dream.sites.map(s=>({x:s.x,y:s.y,id:'site:'+s.id,label:s.actor.name,
    detail:ROLE[s.actor.kind]+' · '+s.name,icon:MOB_ICON[s.actor.kind],kind:'witness',status:clues.has(s.id)?'found':'missing'}));
  targets.push({x:dream.door.x,y:dream.door.y,id:'gate',label:dream.door.name,icon:'▥',kind:'gate',
    status:dream.open?'ready':'locked'});
  targets.push({...dream.exit,id:'exit',label:'Návrat do Gemma Village',icon:'↩',kind:'exit',status:'ready'});
  if (dream.open) targets.push({...dream.finale,id:'finale',label:'Závěr příběhu',icon:'✧',kind:'finale',
    status:dream.done?'complete':'ready'});
  const treasure=combat?.phase==='treasure'&&dream.open;
  if (treasure) targets.push({...combat!.chest,id:'treasure',label:'Věžní poklad',icon:'◆',kind:'treasure',
    detail:'U paty severovýchodní věže',status:'ready'});
  const stage = treasure?'Všech deset strážců padlo. Otevři věžní truhlu.':dream.done?'Příběh je dokončený. Vrať se k průchodu.':dream.open?'Projdi bránou k závěru příběhu.':
    clues.size===3?'Vrať se k bráně a vyřeš runy.':'Najdi svědky a získej jejich stopy.';
  return {...core,scope:'dream:'+dream.area.x+':'+dream.area.y+':'+dream.title,
    stage,bounds:dream.area,targets,recommended:treasure?'treasure':dream.done?'exit':dream.open?'finale':clues.size===3?'gate':undefined};
}

export function recommendedTarget(model:AdventureModel,at?:Point) {
  if (model.recommended) return model.targets.find(t=>t.id===model.recommended);
  const missing=model.targets.filter(t=>t.kind==='witness'&&t.status==='missing');
  return at ? missing.reduce<AdventureTarget|undefined>((best,t)=>!best||square(t,at)<square(best,at)?t:best,undefined):missing[0];
}

/** Three states: unknown (0), traversable (1), known obstacle (2). */
export function knownWalk(model:AdventureModel|undefined, regions:Iterable<Region>) {
  const b=model?.bounds;
  if (!model||!b || b.width<1 || b.height<1 || b.width*b.height>4096) return undefined;
  const cells=new Uint8Array(b.width*b.height);
  const ix=(x:number,y:number)=>x>=b.x&&x<b.x+b.width&&y>=b.y&&y<b.y+b.height
    ?(y-b.y)*b.width+x-b.x:-1;
  for (const r of regions) {
    for(let y=Math.max(b.y,r.y);y<Math.min(b.y+b.height,r.y+r.height);y++)
      for(let x=Math.max(b.x,r.x);x<Math.min(b.x+b.width,r.x+r.width);x++) {
        const tile=r.tiles[y-r.y]?.[x-r.x];
        if(tile) cells[ix(x,y)]=tile==='.'||tile==='='?1:2;
      }
  }
  for(const t of model.targets) if(t.kind==='gate'&&t.status==='locked'&&ix(t.x,t.y)>=0) cells[ix(t.x,t.y)]=2;
  return {cells,ix,b};
}
export type KnownWalk = ReturnType<typeof knownWalk>;

/** Only traverses received passable cells. The target's own tile may be locked. */
export function nextStep(graph:KnownWalk,from:Point,target:Point):Point|undefined {
  if(!graph||reached(from,target)) return;
  const {cells,ix,b}=graph;
  const start=ix(from.x,from.y);
  if(start<0||cells[start]!==1||ix(target.x,target.y)<0) return;
  const first=new Int16Array(cells.length).fill(-1), queue=new Uint16Array(cells.length);
  first[start]=start;
  let head=0,tail=1;queue[0]=start;
  const xy=(i:number)=>({x:b.x+i%b.width,y:b.y+Math.floor(i/b.width)});
  while(head<tail) {
    const current=queue[head++], p=xy(current);
    if(reached(p,target)) return xy(first[current]);
    for(const [dx,dy] of steps) {
      const i=ix(p.x+dx,p.y+dy);
      if(i<0||cells[i]!==1||first[i]!==-1) continue;
      first[i]=current===start?i:first[current];
      queue[tail++]=i;
    }
  }
}
function canSee(graph:KnownWalk,from:Point,target:Point) {
  if(reached(from,target)) return true;
  if(!graph) return false;
  const dx=target.x-from.x,dy=target.y-from.y;
  // Supercover: when crossing a grid corner, no name through corner walls.
  const n=Math.max(Math.abs(dx),Math.abs(dy))*2;
  let lx=from.x,ly=from.y;
  const walk=(x:number,y:number)=>graph.cells[graph.ix(x,y)]===1;
  for(let i=1;i<=n;i++) {
    const x=Math.round(from.x+dx*i/n),y=Math.round(from.y+dy*i/n);
    if(!walk(x,y)|| (x!==lx&&y!==ly&&(!walk(x,ly)||!walk(lx,y)))) return false;
    lx=x;ly=y;
  }
  return true;
}

const element = <K extends keyof HTMLElementTagNameMap>(tag:K, id?:string) => {
  const node=document.createElement(tag);
  if(id) node.dataset.testid=id;
  return node;
};
const distanceFormat = new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:2});

export function mountAdventureNavigation(host:HTMLElement, options:{
  regions:()=>Iterable<Region>; selection:(id?:string)=>void; orientation:(p?:Point,h?:number)=>void;
}) {
  const overlay = element('aside','adventure-guidance');
  overlay.className='adventure-guidance'; overlay.hidden=true;overlay.setAttribute('aria-label','Navigace k cíli');
  const arrow=element('span','adventure-direction');
  arrow.className='adventure-direction';arrow.textContent='↑';arrow.setAttribute('aria-hidden','true');
  const body=element('div');body.className='adventure-guide-content';
  const name=element('strong','adventure-target-name');
  const text=element('span','adventure-distance');text.className='adventure-guide-distance';
  const hint=element('span','adventure-guidance-mode');hint.className='adventure-guide-mode';
  body.append(name,text,hint);
  const clear=element('button','adventure-target-clear');clear.className='adventure-target-clear';clear.type='button';
  clear.textContent='×';clear.setAttribute('aria-label','Zrušit navigační cíl');
  overlay.append(arrow,body,clear);
  const entity=element('p','adventure-witness-name');
  entity.className='adventure-witness-name';entity.hidden=true;
  host.append(overlay,entity);

  let model:AdventureModel|undefined, position:Point|undefined, scope='', selected:string|undefined;
  let heading=0, flatBearing=0, in3d=false, showing=false, online=false;
  let grid:KnownWalk, dirty=true, step:Point|undefined, pathDirty=true;
  let pending=0;
  function setText(el:HTMLElement,value:string) { if(el.textContent!==value) el.textContent=value; }
  function metric(key:string,value:string) { if(overlay.dataset[key]!==value) overlay.dataset[key]=value; }
  function queue() {
    if(pending||(!model&&!showing)) return;
    pending=requestAnimationFrame(()=>{pending=0;update();});
  }
  function update() {
    const active=online&&!!position&&!!model;
    if(active && dirty && (selected||in3d)) {grid=knownWalk(model,options.regions());dirty=false;}
    const current=selected&&model?.targets.find(t=>t.id===selected);
    const target=active&&current ? current : undefined;
    showing=!!target;
    if(overlay.hidden===!!target) overlay.hidden=!target;
    if(target&&position) {
      if(pathDirty) {step=nextStep(grid,position,target);pathDirty=false;}
      const here=reached(position,target);
      const angle=relativeAngle(bearing(position,step??target),in3d?heading:0);
      const degrees=here?0:Math.round(angle*180/Math.PI);
      const rotation='rotate('+degrees+'deg)';
      if(arrow.style.transform!==rotation) arrow.style.transform=rotation;
      const distance=directDistance(position,target);
      metric('target',target.id);
      metric('angle',String(degrees));
      metric('route',here?'near':step?'known':'direct');
      metric('distance',distance.toFixed(2));
      setText(name,target.icon+' '+target.label);
      setText(text,here?'Jsi u cíle · Akce':
        distanceFormat.format(distance)+' m vzdušnou čarou'+(in3d?' · '+facingName(angle):''));
      setText(hint,here?'':step?'Po známé cestě':'Přímý směr, ne cesta');
      setText(arrow,here?'✓':'↑');
    } else if(overlay.dataset.target!==undefined) {
      delete overlay.dataset.target;
    }
    const witness=active&&in3d&&position ? model!.targets
      .filter(t=>t.kind==='witness'&&square(t,position!)<=9)
      .sort((a,b)=>square(a,position!)-square(b,position!))
      .find(t=>canSee(grid,position!,t)&&(reached(position!,t)||Math.abs(relativeAngle(bearing(position!,t),heading))<.67)) : undefined;
    if(entity.hidden===!!witness) entity.hidden=!witness;
    if(witness) setText(entity,witness.icon+' '+witness.label+' · '+(witness.status==='found'?'Stopa získána':'Oslov svědka'));
  }
  function select(id?:string) {
    if(id&&!model?.targets.some(t=>t.id===id)) return;
    if(selected===id) { update(); return; }
    selected=id; pathDirty=true;options.selection(id);update();
  }
  clear.addEventListener('click',()=>{select();host.focus({preventScroll:true});});
  return {
    apply(next?:AdventureModel) {
      model=next; dirty=pathDirty=true;
      if(next && (next.scope!==scope || (selected&&!next.targets.some(t=>t.id===selected)))) {
        if(selected) {selected=undefined; options.selection();}
        scope=next.scope;
      }
      update();
    },
    position(p?:Point) {
      if(p?.x===position?.x && p?.y===position?.y) return;
      if(p&&position&&Math.abs(p.x-position.x)+Math.abs(p.y-position.y)===1) flatBearing=bearing(position,p);
      position=p;pathDirty=true;
      options.orientation(p,in3d?heading:flatBearing);
      update();
    },
    rotation(active:boolean,radians:number) {
      if(in3d===active&&heading===radians) return;
      in3d=active;heading=radians;
      options.orientation(position,in3d?heading:flatBearing);
      update();
    },
    terrain() {dirty=pathDirty=true;if(selected||in3d) queue();},
    online(next:boolean) {online=next;update();},
    reset() {scope='';model=undefined;position=undefined;in3d=false;flatBearing=0;grid=undefined;dirty=pathDirty=true;
      if(pending) {cancelAnimationFrame(pending);pending=0;}
      select();},
    selected:()=>selected,
    choose:select,
  };
}
