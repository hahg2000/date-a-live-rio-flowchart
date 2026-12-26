// The offline table contains only VM-derived edges. Fields occupy dense slots
// [Prm..., local flags..., prologue inputs...]. No save or mark is mutated.
const dagCache={dag:null};
function transitionDag(){
  const dag=data?.transitionDag;
  if(dag?.version!==2||dag.unsupported?.length)return null;
  if(dagCache.dag!==dag){
    dagCache.dag=dag;
    dagCache.scripts=new Map(dag.stageNodes.map(id=>{
      const path=id.split('#')[0];
      return [path.toLowerCase(),path]
    }));
    dagCache.decisions=new Set(dag.decisionNodes);
    dagCache.menus=new Map();
    for(const [id,pc] of Object.entries(dag.menuOffsets||{})){
      const path=id.split('#')[0];
      if(!dagCache.menus.has(path))dagCache.menus.set(path,[]);
      dagCache.menus.get(path).push([pc,id])
    }
  }
  return dag
}

function dagOffset(row){
  return Number(row.anchor?.offset??row.anchor?.file_off??row.file_off??row.lineOffset)
}

function dagAtMenu(menus,pc){
  return menus?.find(([offset,id])=>offset===pc||dagCache.dag.choicePcs?.[id]?.includes(pc))?.[1]
}

function dagMenu(script,row){
  const menus=dagCache.menus.get(script),pc=dagOffset(row);
  if(!menus)return null;
  const menu=dagAtMenu(menus,pc);
  if(menu)return menu;
  if(menus.length>1&&pc>0){
    // An answer bypassing menu #1 may be stored *after* its code. Follow
    // the containing VM segment, not the most recent numeric offset.
    const graph=dagCache.dag.transitions;
    const owners=new Set();
    for(const id of [script,...menus.map(([,id])=>id)]){
      for(const [to,,,,lines] of graph[id]){
        if(lines.some(([lo,hi])=>lo<=pc&&pc<=hi))
          owners.add(menus.some(([,id])=>id===to)?to:id)
      }
    }
    if(owners.size===1)return [...owners][0]
  }
  return menus.find(([,id])=>id===row.nodeId)?.[1]??(menus.length===1?menus[0][1]:null)
}

function dagPosition(row){
  const dag=transitionDag();
  if(!dag||typeof row.script!=='string')return row;
  const script=dagCache.scripts.get(scriptPath(row.script));
  let id;
  if(dagCache.menus.get(script)?.length>1)id=dagMenu(script,row);
  if(dag.endings?.[script]&&!dagCache.menus.has(script)){
    const pair=Object.entries(independentEndings).find(([,v])=>v.script===script);
    if(pair)id=pair[0].split(':')[0]
  }
  if(!id||id===row.nodeId)return row;
  const node=lookup.get(id);
  return {...row,nodeId:id,chapter:node.chapter,nodeName:node.title}
}

function dagStageKey(row){
  const script=dagCache.scripts.get(scriptPath(row.script));
  if(!script||script.startsWith('1st/nig_')&&![1,2,3].includes(row.prm?.[10]))return null;
  // Use the actual line, including lines after the menu and no-menu events.
  // A nearby node in a different file is only a canvas location.
  const pc=dagOffset(row),kind=row.anchor?.kind;
  const menus=dagCache.menus.get(script);
  if(kind==='SetChoice'||kind==='ShowChoices'||dagAtMenu(menus,pc))
    return dagMenu(script,row);
  if(!menus&&dagCache.decisions.has(script+'#0')&&kind!=='ScriptStart')return script+'#0';
  if((!kind||kind==='Mes'||kind==='Ending')&&Number.isInteger(pc)&&pc>0)return script+'@'+pc;
  if(kind==='ScriptStart')return script;
  if(menus)return dagMenu(script,row)||script+'#scene';
  return script+'#scene'
}

function dagTest(expr,state){
  if(!Array.isArray(expr))return expr;
  const op=expr[0];
  if(op==='r')return state[expr[1]];
  const a=dagTest(expr[1],state);
  if(op==='!')return !a;
  const b=dagTest(expr[2],state);
  switch(op){
    case '&&':return a&&b;
    case '||':return a||b;
    case '==':return a===b;
    case '!=':return a!==b;
    case '<=':return a<=b;
    case '<':return a<b;
    case '>=':return a>=b;
    case '>':return a>b;
    case '+':return (a+b)|0;
    default:throw new Error('未知守卫 '+op)
  }
}

function dagApply(state,ops,length=ops.length){
  if(!length)return state;
  const out=state.slice();
  for(let j=0;j<length;j++){
    const [tag,i,v]=ops[j];
    out[i]=tag==='+'?(out[i]+v)|0:tag==='c'?out[v]:v
  }
  return out
}

// [min, max] at the input of a segment. In reverse, an addition shifts the
// interval, a write kills it, and a copy transfers it to the source field.
function dagPreimage(after,ops,length=ops.length){
  const before=after.slice();
  for(let j=length-1;j>=0;j--){
    const [tag,i,v]=ops[j], k=i*2, lo=before[k], hi=before[k+1];
    if(tag==='+'){before[k]-=v;before[k+1]-=v;continue}
    before[k]=-Infinity;before[k+1]=Infinity;
    if(tag==='c'){
      const src=v*2;
      before[src]=Math.max(before[src],lo);
      before[src+1]=Math.min(before[src+1],hi);
      if(before[src]>before[src+1])return null
    }else if(v<lo||v>hi)return null
  }
  return before
}
function dagUnion(hull,next){
  if(!hull)return next;
  for(let i=0;i<hull.length;i+=2){
    hull[i]=Math.min(hull[i],next[i]);
    hull[i+1]=Math.max(hull[i+1],next[i+1])
  }
  return hull
}
function dagMatches(state,bounds){
  for(let i=0;i<state.length;i++){
    if(state[i]<bounds[2*i]||state[i]>bounds[2*i+1])return false
  }
  return true
}
function dagPlan(dag,target,gate,exact,prior){
  const [base,offset]=target.split('@'),pc=Number(offset);
  const scene=base.endsWith('#scene'),script=base.replace(/#scene$/,'');
  const suffix=new Map(),plan=[];
  for(let j=dag.order.length-1;j>=0;j--){
    const n=dag.order[j],side=dag.sideScripts[n],at=n===target||side===target;
    const here=(scene||offset)&&(side||n.split('#')[0])===script;
    let hull=at?exact.slice():null;
    const keep=[];
    for(let edge of dag.transitions[n]){
      if(prior){
        if(dag.sideScripts[edge[0]]&&dag.overnight.maps.includes(n))continue;
        if(edge[0]==='1st/day03_01a'){
          edge=edge.slice();
          edge[3]=edge[3].concat(prior.effects)
        }
      }
      const [to,,,ops,lines,mask]=edge;
      if(!(mask&(1<<gate)))continue;
      const after=suffix.get(to);
      const pre=after&&dagPreimage(after,ops);
      if(pre)hull=dagUnion(hull,pre);
      let stops=null;
      if(here){
        const lengths=new Set(scene?[0]:[]);
        for(const [lo,hi,len] of lines)if(scene||lo<=pc&&pc<=hi)lengths.add(len);
        for(const len of lengths){
          const bound=dagPreimage(exact,ops,len);
          if(bound){
            hull=dagUnion(hull,bound);
            (stops??=[]).push(len)
          }
        }
      }
      if(pre||stops)keep.push({edge,stops,after:pre?after:null})
    }
    if(hull)suffix.set(n,hull);else suffix.delete(n);
    plan.push({n,at,hull,keep})
  }
  return plan.reverse()
}

// Per-node option masks with path counts. Absent nodes implicitly have
// mask zero. Multiple visits on a map are a set, not competing votes.
function dagMerge(slot,key,state,entry,choice){
  let dest=slot.get(key);
  if(!dest){
    dest={state,count:0,hits:new Map()};
    slot.set(key,dest)
  }
  dest.count+=entry.count;
  function add(n,mask,visits){
    if(!dest.hits.has(n))dest.hits.set(n,new Map());
    const counts=dest.hits.get(n);
    counts.set(mask,(counts.get(mask)||0)+visits)
  }
  let missing=entry.count;
  for(const [n,counts] of entry.hits){
    const bit=choice&&choice[0]===n?1<<choice[1]:0;
    for(const [mask,visits] of counts){
      add(n,mask|bit,visits);
      if(bit)missing-=visits
    }
  }
  if(choice&&missing)add(choice[0],1<<choice[1],missing)
}

function dagPrior(dag,target,prm,flags){
  if(!dag.overnight||prm[10]!==3||!/^1st\/(day03_|nig_)/.test(target)||
    target.startsWith('1st/day03_RINNE1')||target==='1st/day03_01a'||target==='1st/day03_01a#scene'||
    prm[24]==null||prm[25]==null||flags.length<=35)return null;
  const visits=prm[24]+prm[25],inside=target.startsWith('1st/nig_')&&!target.includes('@');
  if(inside&&visits===1&&target.endsWith('#scene'))return null;
  const wanted=[visits?null:prm[11],visits>Number(inside)?null:prm[12],flags[27],flags[35]];
  const rows=dag.overnight.rows.filter(([values])=>values.every((v,i)=>wanted[i]==null||v===wanted[i]));
  if(!rows.length)return null;
  return {rows,effects:dag.overnight.fields.map((i,j)=>['=',i,rows[0][0][j]])}
}

function dagProduct(maps,rows,count,hits){
  const weight=rows.reduce((sum,[,k])=>sum+k,0);
  for(const [n,bucket] of hits)if(!maps.includes(n)){
    for(const [mask,k] of bucket)bucket.set(mask,k*weight)
  }
  maps.forEach((n,j)=>{
    const sides=new Map(),story=hits.get(n)||new Map(),result=new Map();
    for(const [,,groups] of rows)for(const [mask,k] of groups[j])
      sides.set(mask,(sides.get(mask)||0)+k);
    const missing=(m,total)=>{for(const v of m.values())total-=v;if(total)m.set(0,total)};
    missing(sides,weight);missing(story,count);
    for(const [x,a] of story)for(const [y,b] of sides)
      if(x|y)result.set(x|y,(result.get(x|y)||0)+a*b);
    hits.set(n,result)
  });
  return count*weight
}

function solveDag(dag,target,prm,flags){
  let gate=0;
  dag.gateFields.forEach((i,b)=>{if(flags[i])gate|=1<<b});
  const exact=new Float64Array(dag.width*2),root=new Int32Array(dag.width);
  for(let i=0;i<dag.width;i++){
    const v=i<dag.prmFields.length?prm[dag.prmFields[i]]:flags[dag.flagFields[i-dag.prmFields.length]];
    exact[i*2]=v??-Infinity;exact[i*2+1]=v??Infinity
  }
  for(const i of dag.roots[gate])root[i]=1;
  root[dag.mirror[0]]=flags[dag.mirror[1]]?1:0;
  const pending=new Map(),final=new Map();
  const initial=state=>({state,count:1,hits:new Map()});
  pending.set(dag.start,new Map([[0,initial(root)]]));
  const prior=dagPrior(dag,target,prm,flags);
  for(const {n,at,hull,keep} of dagPlan(dag,target,gate,exact,prior)){
    const states=pending.get(n);
    if(!states)continue;
    pending.delete(n);
    if(!hull)continue;
    for(const entry of states.values()){
      const state=entry.state;
      if(!dagMatches(state,hull))continue;
      if(at&&dagMatches(state,exact)){
        dagMerge(final,0,state,entry,null);
        continue
      }
      for(const {edge,stops,after} of keep){
        const [to,ci,guard,ops]=edge;
        if(!guard.every(t=>dagTest(t,state)))continue;
        const choice=ci>=0&&!n.startsWith('1st/start')?[n,ci]:null;
        if(stops?.some(len=>dagMatches(dagApply(state,ops,len),exact))){
          dagMerge(final,0,state,entry,choice);
          continue
        }
        if(!after)continue;
        const next=dagApply(state,ops);
        if(to===n&&next.every((v,i)=>v===state[i]))continue;
        if(!dagMatches(next,after))continue;
        if(!pending.has(to))pending.set(to,new Map());
        const slot=pending.get(to),key=next.join(',');
        if(n.startsWith('1st/start')||n==='1st/day01_01b')slot.set(key,initial(next));
        else dagMerge(slot,key,next,entry,choice)
      }
    }
  }
  let {count,hits}=final.get(0)||{count:0,hits:[]};
  if(count&&prior)count=dagProduct(dag.overnight.maps,prior.rows,count,hits);
  const evidence=new Map(),ambiguity=new Map();
  for(const [id,counts] of hits){
    let union=0,common=-1,present=0;
    for(const [mask,visits] of counts){
      union|=mask;common&=mask;present+=visits
    }
    if(present!==count)common=0;
    let options=0;
    for(let i=0;i<31&&(1<<i)<=union;i++){
      if(common&(1<<i))evidence.set(id+':'+i,{paths:count});
      else if(union&(1<<i))options++
    }
    if(options){
      let visited=0;
      for(const [mask,v] of counts)if(mask&~common)visited+=v;
      ambiguity.set(id,{paths:count,options,visited})
    }
  }
  return {count,evidence,ambiguity,gate}
}

function inferEarlyChoices(row){
  const dag=transitionDag();
  if(!dag||typeof row?.script!=='string'||!Array.isArray(row.flags_8100))return null;
  const stage=dagStageKey(row),prm=row.prm||{},flags=row.flags_8100;
  if(!stage)return null;
  // Legacy feeds without scores or a complete flag bank retain only their
  // direct script/flag evidence. Never construct zeroes for unknown fields.
  if(flags.length<=Math.max(...dag.flagFields)||![2,3,4,5,6,8,9,10].every(i=>Number.isInteger(prm[i])))return null;
  const res=solveDag(dag,stage,prm,flags);
  const parts=[row.script];
  for(const i of [2,3,4,5,6,7,8,9,16])if(prm[i])parts.push('Prm['+i+'] = '+prm[i]);
  for(const i of dag.flagFields)if(flags[i])parts.push('0x8100['+i+'] = 1');
  const reason='Script.pck 转移表反推（'+parts.join(' · ')+'） · '+
    (res.count===1?'唯一可行组合':'全部 '+res.count+' 种可行组合均包含此选择');
  const evidence=new Map();
  for(const key of res.evidence.keys())evidence.set(key,reason);
  return {stage,gate:res.gate,count:res.count,evidence,ambiguity:res.ambiguity,nodeIds:dagCache.decisions}
}
