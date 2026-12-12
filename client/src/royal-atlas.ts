/** Royal Edition art: one shared pixel atlas; no photos, extra sampler or live lights. */
export const ROYAL_ATLAS = {width:256,height:256,skyTop:192} as const;
export const ROYAL_TEXTURES = ['royalStone','royalTrim','royalRoof','royalBanner','royalGlass','royalFlame','royalPaving','royalPine'] as const;
type RoyalTexture = typeof ROYAL_TEXTURES[number];

function polygon(g:CanvasRenderingContext2D, color:string, points:readonly (readonly [number,number])[]) {
  g.fillStyle=color;
  g.beginPath();
  points.forEach(([x,y],i)=>i ? g.lineTo(x,y) : g.moveTo(x,y));
  g.closePath(); g.fill();
}

export function paintRoyalTile(g:CanvasRenderingContext2D,name:string):boolean {
  if (!(ROYAL_TEXTURES as readonly string[]).includes(name)) return false;
  const px=(c:string,x:number,y:number,w:number,h:number)=>{g.fillStyle=c; g.fillRect(x,y,w,h);};
  switch (name as RoyalTexture) {
    case 'royalStone':
    case 'royalTrim':
    case 'royalPaving': {
      const theme=name==='royalStone' ? ['#a28b72','#b6a086','#867563','#685e59'] :
        name==='royalTrim' ? ['#c5aa86','#d7bc94','#a2876c','#806c59'] :
        ['#817464','#a3947e','#6e6459','#54504d'];
      const row=name==='royalPaving'?8:11;
      px(theme[3],0,0,32,32);
      for(let y=0;y<32;y+=row) for(let x=-(Math.floor(y/row)%2)*7;x<32;x+=16) {
        const col=((x+7)*3+y*5)%4===0 ? 2 : 0;
        px(theme[col],x,y,15,row-1); px(theme[1],x,y,14,1);
        px(theme[2],x+13,y+1,2,row-3);
        px(theme[2],x+4,y+3,2,1); px(theme[1],x+9,y+row-4,2,1);
      }
      break;
    }
    case 'royalRoof':
      px('#253750',0,0,32,32);
      for(let y=0;y<32;y+=6) for(let x=-(Math.floor(y/6)%2)*4;x<32;x+=8) {
        px('#455575',x,y,7,5); px('#65708a',x,y,7,1); px('#19293d',x+6,y+1,1,4);
      }
      break;
    case 'royalBanner':
      polygon(g,'#14283e',[[0,0],[32,0],[32,24],[16,32],[0,24]]);
      polygon(g,'#2e4a77',[[2,1],[30,1],[30,23],[16,30],[2,23]]);
      px('#d7a24f',2,1,2,22); px('#d7a24f',28,1,2,22);
      polygon(g,'#e4ad55',[[8,7],[24,7],[23,19],[16,25],[9,19]]);
      polygon(g,'#183356',[[10,9],[22,9],[21,18],[16,22],[11,18]]);
      px('#f7cf70',12,13,8,2); px('#f7cf70',15,11,2,7);
      px('#f7cf70',12,16,2,2); px('#f7cf70',18,16,2,2);
      break;
    case 'royalGlass':
      polygon(g,'#42303a',[[0,32],[0,11],[16,0],[32,11],[32,32]]);
      polygon(g,'#74574b',[[3,32],[3,12],[16,3],[29,12],[29,32]]);
      polygon(g,'#af784d',[[5,32],[5,13],[16,5],[27,13],[27,32]]);
      for(let x=6;x<28;x+=6) px(x%4 ? '#f5c376' : '#bc866f',x,14,4,16);
      px('#644651',5,20,22,2); px('#f9d998',14,9,4,6);
      break;
    case 'royalFlame':
      polygon(g,'#e07837',[[7,27],[5,18],[10,12],[13,16],[19,4],[25,15],[26,24],[21,30],[11,31]]);
      polygon(g,'#ffb856',[[10,28],[9,20],[14,15],[16,19],[20,12],[23,21],[21,28]]);
      polygon(g,'#fff0b0',[[13,28],[13,23],[18,18],[20,23],[19,28]]);
      break;
    case 'royalPine':
      px('#433832',14,16,4,16); px('#786450',15,24,1,8);
      for(let y=0;y<25;y+=5) {
        const span=4+Math.floor(y*.36);
        polygon(g,'#314439',[[16,y],[16+span,y+10],[16-span,y+10]]);
        polygon(g,'#667055',[[16,y],[16+span/2,y+7],[16-span,y+9]]);
      }
      break;
  }
  return true;
}

/** Equirectangular strip. Repeated ridge endpoints prevent a seam while turning. */
export function paintRoyalSky(g:CanvasRenderingContext2D) {
  g.save();
  g.translate(0,ROYAL_ATLAS.skyTop);
  g.scale(1,(ROYAL_ATLAS.height-ROYAL_ATLAS.skyTop)/96);
  const W=256,H=96;
  const gradient=g.createLinearGradient(0,0,0,H);
  [['0','#364263'],['.35','#815f80'],['.55','#d78a79'],['.72','#f5b784'],['.86','#cc9589'],['1','#82758a']]
    .forEach(([stop,color])=>gradient.addColorStop(Number(stop),color));
  g.fillStyle=gradient;g.fillRect(0,0,W,H);
  for(const [w,h,color] of [[11,10,'#ffc68f'],[7,7,'#ffd7a3'],[5,5,'#fff0c1']] as const){
    g.fillStyle=color;g.beginPath();g.ellipse(108,66,w,h,0,0,2*Math.PI);g.fill();
  }
  // Flat cloud planes recall the illustrated reference without particle CPU.
  for(let i=0;i<16;i++){
    const x=(i*67+23)%W,y=(i*7+12)%42+16;
    const span=12+(i*11)%34;
    for(const u of [x-W,x,x+W]) {
      polygon(g,i%2 ? '#a97990' : '#c38994',[[u,y+2],[u+span*.21,y-2],[u+span*.46,y],[u+span*.73,y-1],
        [u+span,y+3],[u+span*.50,y+5],[u+span*.22,y+4]]);
      polygon(g,'#df9f9e',[[u+2,y+3],[u+span*.35,y+3],[u+span*.71,y+2],[u+span,y+3],[u+span*.55,y+4]]);
    }
  }
  const ridge=(bottom:number,phase:number,color:string,highlight?:string)=>{
    const peaks: [number,number][]=[];
    for(let i=0;i<=32;i++) {
      const k=(i+phase)%32;
      const dip=((k*19)%17 + ((k*13+k*k)%11)*.7);
      peaks.push([i*8,bottom-dip*.83]);
    }
    polygon(g,color,[[0,H],...peaks,[W,H]]);
    if(highlight) for(let i=1;i<peaks.length-1;i++){
      const [x,y]=peaks[i];
      if(y<bottom-11&&y<peaks[i-1][1]&&y<=peaks[i+1][1])
        polygon(g,highlight,[[x,y],[x+5,y+7],[x+1,y+5],[x-3,y+6]]);
    }
  };
  ridge(92,0,'#8e7786','#cca19c');
  ridge(100,13,'#6d637a');
  ridge(108,21,'#544f68');
  g.restore();
}
