// Read a VM comparison run from stdin. No browser or game process required.
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {dag,cases}=JSON.parse(fs.readFileSync(0,'utf8'));
const source=fs.readFileSync(path.join(__dirname,'../web/early_infer.js'),'utf8');
const solve=require('node:vm').runInThisContext(source+'\nsolveDag');
const timings=[];
for(const c of cases){
  const start=performance.now();
  const result=solve(dag,c.stage,c.prm,c.flags);
  timings.push(performance.now()-start);
  assert.equal(result.count,c.paths,c.label+' '+c.stage);
  assert.deepEqual([...result.evidence.keys()].sort(),c.evidence,c.label);
  assert.deepEqual(Object.fromEntries(result.ambiguity),c.ambiguity,c.label);
}
console.log('JS verified',cases.length,'worst first pass, ms',Math.max(...timings).toFixed(3),
  cases[timings.indexOf(Math.max(...timings))].label);
const third=timings.filter((_,i)=>cases[i].stage.startsWith('1st/day03_')).sort((a,b)=>a-b);
console.log('Day 3',third.length,'p50 / p95 / max ms',
  ...[.5,.95,1].map(q=>third[Math.ceil(q*third.length)-1].toFixed(3)));
for(const c of cases.filter(c=>['#09','#14','#16','#17','6/28-1st/day03_ORIGAMI1#1',
    '6/28-1st/day03_TOUKA2#1','6/28-1st/day03_03','return-2-1-2'].includes(c.label))){
  const durations=[];
  for(let i=0;i<100;i++){
    const t=performance.now();
    solve(dag,c.stage,c.prm,c.flags);
    durations.push(performance.now()-t)
  }
  durations.sort((a,b)=>a-b);
  console.log(c.label,'p50 / p95 (ms)',durations[49].toFixed(3),durations[94].toFixed(3))
}
