import type { CombatWeapon, GuardPose } from './protocol';
/** Castle loot and fictional enemies share the existing pixel atlas. */
export const COMBAT_TEXTURES = ['zombie',  'zombieWounded', 'guardIdle', 'guardStepA', 'guardStepB', 'guardCover', 'guardWindup',
  'guardAttack', 'guardHit', 'photonBolt', 'chestWood', 'chestGold', 'combatLock'] as const;
type CombatTexture = typeof COMBAT_TEXTURES[number];

export function guardTexture(pose: GuardPose, x: number, y: number) {
  switch (pose) {
    case 'walk': return (x+y)%2 ? 'guardStepA' : 'guardStepB';
    case 'guard': return 'guardCover';
    case 'windup': return 'guardWindup';
    case 'attack': return 'guardAttack';
    case 'hit': return 'guardHit';
    default: return 'guardIdle';
  }
}

function pixels(g: CanvasRenderingContext2D) {
  return (color:string, x:number,y:number,w:number,h:number) => {
    g.fillStyle=color; g.fillRect(x,y,w,h);
  };
}

export function paintCombatTile(g: CanvasRenderingContext2D, name: string) {
  if (!(COMBAT_TEXTURES as readonly string[]).includes(name)) return false;
  const px=pixels(g);
  switch (name as CombatTexture) {
    case 'zombie':
    case 'zombieWounded': {
      // Green skin, asymmetric tunic and purple shreds read distinctly from
      // the village's human/AI avatars, even on a small low-quality canvas.
      px('#171a24',8,27,6,4); px('#171a24',18,27,6,4);
      px('#494158',9,23,5,6); px('#494158',18,23,5,6);
      px('#202430',7,12,17,14); px('#6e7651',9,13,13,10);
      px('#3d4840',9,20,13,4); px('#989066',10,13,3,7);
      px('#7fa653',12,3,10,9); px('#3e694c',12,3,10,2);
      px('#586f45',19,6,3,7); px('#86a660',13,10,7,3);
      px('#25283b',13,10,4,1); px('#212637',14,7,2,2);
      px(name==='zombieWounded'?'#ffca91':'#fae76a',18,7,2,2);
      px('#345344',3,13,6,7); px('#86ac61',3,14,4,4);
      px('#345344',22,13,7,6); px('#96b160',26,14,3,3);
      if (name==='zombieWounded') { px('#a980b0',9,15,2,5); px('#c2a8c1',10,16,5,2); }
      break;
    }
    case 'photonBolt':
      px('#236695',4,13,24,6); px('#57b7e9',7,11,18,10);
      px('#7df2ff',8,14,16,4); px('#e3ffff',13,13,6,6);
      break;
    case 'guardIdle': case 'guardStepA': case 'guardStepB': case 'guardCover':
    case 'guardWindup': case 'guardAttack': case 'guardHit': {
      const flinch=name==='guardHit'?-2:0, advance=name==='guardAttack'?2:0;
      const body=flinch+advance;
      const a=name==='guardStepA'?2:name==='guardStepB'?-2:0;
      px('#37364e',9+body,14,14,10);
      px('#343b50',10+a+body,21,5,8); px('#717e99',11+a+body,22,3,5);
      px('#343b50',17-a+body,21,5,8); px('#a2aac0',18-a+body,22,3,5);
      px('#272b3c',9+a+body,28,6,3); px('#272b3c',17-a+body,28,6,3);
      px(name==='guardHit'?'#ffbfba':'#a3aec2',10+body,11,12,10);
      px('#616e88',10+body,17,12,5); px('#3e4c69',9+body,19,14,2);
      px('#283b64',14+body,12,5,10); px('#f8c56d',15+body,14,3,3);
      px('#d9a25a',10+body,21,12,2); px('#ffe196',15+body,21,3,2);
      px('#555f75',11+body,3,11,9); px('#d5e0e6',12+body,3,9,3);
      px('#a1b0c5',12+body,6,9,5); px('#26334a',13+body,7,9,2);
      px('#f5ce75',18+body,7,2,1); px('#4b72ae',15+body,1,7,2);
      px('#7a8aa8',7+body,12,5,6); px('#d5e0e6',7+body,12,4,2);
      px('#7a8aa8',21+body,12,5,6);
      if (name==='guardCover') {
        px('#d5e0e6',5,12,22,2); px('#637994',5,14,19,1);
        px('#eabc6e',23,10,2,8); px('#34405c',25,13,4,2);
      } else if (name==='guardAttack') {
        for(let i=0;i<15;i++) px(i<8?'#fbf2cc':'#a7bed2',16+i,17-Math.floor(i/3),2,2);
        px('#eabc6e',15,15,2,7);
      } else {
        const y=name==='guardWindup'?0:4+a;
        px('#cbe2f1',25,y,2,13); px('#6985a1',27,y+2,1,11);
        px('#eabc6e',23,y+12,7,2); px('#34405c',25,y+14,3,3);
      }
      break;
    }
    case 'chestWood':
      px('#744427',0,0,32,32);
      for (const y of [0,8,16,24]) {
        px('#432a25',0,y,32,1); px('#a86c3b',0,y+1,32,2);
        px('#875233',(y*7)%21,y+5,9,1);
      }
      break;
    case 'chestGold':
      px('#b0793f',0,0,32,32); px('#dfa84f',1,1,30,30);
      px('#f8df86',2,2,28,4); px('#9a6936',1,27,30,4);
      px('#ecd16d',7,10,17,4); px('#fbf0b4',5,4,4,4);
      break;
    case 'combatLock':
      px('#3e2e4a',6,11,20,16); px('#f0b958',7,12,18,14);
      px('#eac979',10,3,12,3); px('#eac979',8,5,3,8); px('#eac979',21,5,3,8);
      px('#523542',14,17,4,5); px('#fff0a5',9,14,4,2);
      break;
  }
  return true;
}

/**
 * Screen-space sword with a fixed, tiny bitmap; CSS animation changes only
 * its transform. Pointer events still reach the game and no RAF is added.
 */
export function makeCombatSword(parent: HTMLElement) {
  const view=document.createElement('div'), canvas=document.createElement('canvas');
  view.dataset.testid='retro-combat-sword';
  view.hidden=true;
  view.setAttribute('aria-hidden','true');
  Object.assign(view.style, {
    position:'absolute', right:'clamp(12px, 12%, 190px)', bottom:'-1.6%',
    width:'clamp(88px, 31%, 240px)', maxWidth:'55vh', pointerEvents:'none', zIndex:'1',
  });
  canvas.width=96; canvas.height=96;
  Object.assign(canvas.style,{width:'100%',height:'auto',transformOrigin:'56% 80%'});
  const g=canvas.getContext('2d');
  let weapon: CombatWeapon = 'sword';
  const draw=()=>{
    if (!g) return;
    g.clearRect(0,0,96,96);
    // Steel blade, fuller, bronze crossguard, leather grip and gloved hand.
    const polygon=(color:string, path:readonly (readonly [number,number])[])=>{
      g.fillStyle=color; g.beginPath();
      path.forEach(([x,y],i)=>i ? g.lineTo(x,y) : g.moveTo(x,y));
      g.closePath(); g.fill();
    };
    if (weapon!=='sword') {
      const photon=weapon==='photon';
      polygon('#35293c',[[25,79],[41,69],[55,36],[72,29],[90,37],[92,57],[71,66],[66,96],[28,96]]);
      polygon(photon?'#344576':'#454b5e',[[43,63],[49,40],[70,32],[85,40],[84,52],[68,59],[57,70]]);
      polygon(photon?'#75faff':'#a4a8b7',[[50,43],[69,35],[85,42],[84,47],[66,43],[50,49]]);
      polygon(photon?'#aafcff':'#d09162',[[81,41],[90,42],[89,52],[81,52]]);
      polygon('#262838',[[60,58],[71,56],[68,77],[59,80],[55,69]]);
      if (!photon) polygon('#323746',[[55,62],[62,69],[53,87],[46,81]]);
      else polygon('#5edfeb',[[51,50],[73,45],[70,51],[49,56]]);
      polygon('#725569',[[37,76],[49,71],[60,75],[67,85],[61,96],[32,96]]);
      return;
    }
    polygon('#282438',[[43,63],[53,12],[66,0],[70,18],[57,66]]);
    polygon('#899fb0',[[47,61],[57,14],[66,3],[66,19],[54,63]]);
    polygon('#e5e9d8',[[57,15],[66,3],[62,21],[51,61],[47,61]]);
    polygon('#526d83',[[61,22],[66,19],[54,63],[51,62]]);
    polygon('#6d482f',[[36,57],[68,64],[65,72],[35,65]]);
    polygon('#e8b365',[[36,57],[68,64],[66,68],[35,61]]);
    polygon('#3a2932',[[46,67],[56,69],[52,86],[42,83]]);
    polygon('#846457',[[47,67],[52,68],[48,84],[43,82]]);
    polygon('#452d39',[[36,78],[42,74],[54,77],[59,84],[58,92],[65,96],[28,96]]);
    polygon('#927165',[[35,81],[41,76],[53,78],[55,83],[40,85]]);
    polygon('#665170',[[34,87],[56,85],[61,96],[30,96]]);
  }
  draw();
  view.append(canvas); parent.append(view);
  let motion: Animation | undefined;
  const show=(visible:boolean)=>{
    if (view.hidden===!visible) return;
    if (!visible) { motion?.cancel(); motion=undefined; }
    view.hidden=!visible;
  };
  return {
    show,
    equip(next: CombatWeapon) {
      if (weapon===next) return;
      motion?.cancel(); weapon=next; view.dataset.weapon=weapon; draw();
    },
    guard(active: boolean) {
      canvas.style.transform=active && weapon==='sword'?'translate(-42%,-14%) rotate(-58deg)':'';
    },
    swing() {
      if (view.hidden || typeof canvas.animate!=='function' || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      motion?.cancel();
      if (weapon!=='sword') {
        motion=canvas.animate([{transform:'translate(0,0)',filter:'brightness(1.75)'},
          {transform:'translate(3%,8%)'},{transform:'translate(0,0)'}],{duration:145});
        return;
      }
      motion=canvas.animate([
        {transform:'translate(0,0) rotate(0)'},
        {transform:'translate(8%,9%) rotate(18deg)',offset:.18},
        {transform:'translate(-68%,-21%) rotate(-74deg)',offset:.54},
        {transform:'translate(0,0) rotate(0)'},
      ],{duration:280,easing:'ease-in-out'});
    },
    destroy() { motion?.cancel(); view.remove(); },
  };
}
