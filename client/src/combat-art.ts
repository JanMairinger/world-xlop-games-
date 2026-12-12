/** Castle loot and fictional enemies share the existing pixel atlas. */
export const COMBAT_TEXTURES = ['zombie', 'zombieWounded', 'chestWood', 'chestGold', 'combatLock'] as const;
type CombatTexture = typeof COMBAT_TEXTURES[number];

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
  if (g) {
    // Steel blade, fuller, bronze crossguard, leather grip and gloved hand.
    const polygon=(color:string, path:readonly (readonly [number,number])[])=>{
      g.fillStyle=color; g.beginPath();
      path.forEach(([x,y],i)=>i ? g.lineTo(x,y) : g.moveTo(x,y));
      g.closePath(); g.fill();
    };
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
  view.append(canvas); parent.append(view);
  let motion: Animation | undefined;
  const show=(visible:boolean)=>{
    if (view.hidden===!visible) return;
    if (!visible) { motion?.cancel(); motion=undefined; }
    view.hidden=!visible;
  };
  return {
    show,
    swing() {
      if (view.hidden || typeof canvas.animate!=='function' || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      motion?.cancel();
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
