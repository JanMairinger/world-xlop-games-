/** Scenic overlay only. The identical signed walking grid still comes from Echo. */
const WAYPOINTS = [[31,56],[31,54],[26,54],[26,51],[23,51],[23,47],
  [26,47],[26,42],[31,42],[31,38]] as const;
const route=new Set<number>();
for(let i=1;i<WAYPOINTS.length;i++) {
  const [x0,z0]=WAYPOINTS[i-1],[x1,z1]=WAYPOINTS[i];
  for(let z=Math.min(z0,z1);z<=Math.max(z0,z1);z++)
    for(let x=Math.min(x0,x1);x<=Math.max(x0,x1);x++) route.add(z*64+x);
}
export function royalRoad(x:number,z:number,ox:number,oz:number):boolean {
  const u=x-ox,v=z-oz;
  return u>=0&&u<64&&v>=0&&v<64&&route.has(v*64+u);
}
export function oldApproach(x:number,z:number,ox:number,oz:number):boolean {
  // The straight old route remains open and retains a less formal dirt surface.
  return x-ox===31&&z-oz>38&&z-oz<56&&!royalRoad(x,z,ox,oz);
}
