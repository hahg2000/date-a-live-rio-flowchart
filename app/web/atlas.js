// The overview groups events by day. The expanded atlas addresses the original
// menu IDs directly so that existing bookmarks and choices stay unchanged.
function displayText(value){return String(value??'').replace(/\u3000+/g,' ')}
// The second title puts its cast code last, the third in the middle.
// Keep the original place, actor and event keys intact for save matching.
const sideNames={'08':'令音','09':'神无月',10:'殿町',11:'小珠',12:'燎子',
  13:'亚衣她们',59:'亚衣她们',25:'真那',26:'美纪惠'};
function optionText(item){
  const text=displayText(item.text);
  if(!item.side||item.actor)return text;
  const event=item.event.split('_');
  const name=sideNames[event[item.event.startsWith('2nd/')?2:1]];
  return name?text+' · '+name:text
}
function fillDisplayWord(target,text){
  const value=displayText(text),parts=value.split(' · ');
  const clauses=(part)=>{
    const chunks=part.split(' ');
    chunks.forEach((chunk,i)=>{
      if(i)target.append(' ');
      if(chunks.length>1&&chunk)target.append(el('span','word-clause',chunk));
      else target.append(document.createTextNode(chunk))
    })
  };
  if(parts.length===1){clauses(value);return target}
  parts.forEach((part,i)=>{
    if(i)target.append(' ');
    if(i<parts.length-1)target.append(el('span','keep-before-dot',part+' ·'));
    else clauses(part)
  });
  return target
}
const actors=['十香','折纸','四糸乃','狂三','琴里','八舞','美九','凛祢','或守'];
const palette=getComputedStyle(document.documentElement);
const themeColor=name=>palette.getPropertyValue('--'+name).trim();
const tones=actors.map(name=>themeColor('hero-'+name));
const wires={be:themeColor('wire-be'),main:themeColor('wire-neutral'),mix:themeColor('wire-mix'),
  highlight:themeColor('proof-dot'),flow:themeColor('flow-bg')};
const firstCast=actors.slice(0,5), secondCast=actors.slice(0,7);
const unlockInfo={
  rinne:{
    label:'五人 FLAG END 后重开',cast:firstCast,
    goal:'五人各完成一次 FLAG END 后重新开始。无需集齐好结局。',
    route:'7/2 来电选「接」获得 FLAG END。重开后，6/26 · 地图 1 选教室，6/27 · 地图 1 选楼梯平台。晚间须分到凛祢，6/27 · 地图 2 可选天宫塔。'
  },
  maria:{
    label:'八个好结局后重开',cast:[...secondCast.slice(0,5),'耶俱矢','夕弦','美九'],
    goal:'八人各完成一次好结局后重新开始。八舞姐妹分开计数，无需集齐普通结局。',
    route:'从序章开始或跳过序章均可。专属菜单选「点头」进入鞠亚线，选「沉默」回到共通线。'
  }
};
const scoreCast=[[],[...firstCast,'凛祢'],secondCast,[]];
const chartCast=[[],scoreCast[1],[...secondCast,'或守'],[]];
const scoreIndex=(game,i)=>(game===1?2:258)+i;
const codes=['TOUKA','ORIGAMI','YOSHINO','KURUMI','KOTORI'];
const id1=(s,j=0)=>'1st/'+s+'#'+j, id2=(s,j=0)=>'2nd/'+s+'#'+j, id3=(s,j=0)=>'3rd/'+s+'#'+j;
const firstMap=(day,no)=>id1('day0'+day+'_mp'+no);
const secondMaps=['010_02_99','015_02_99','020_03_99','023_02_99'].map(s=>id2(s));
const byGame=g=>nodes.filter(n=>n.game===g);
const earlyEnds={};
for(const key of Object.keys(data.endingRules?.independent||{})){
  const [id,i]=key.split(':');
  if(id.startsWith('1st/')&&id.endsWith('#0'))(earlyEnds[id.slice(4,-2)]??=[]).push(Number(i))
}
// Examples from the Steam walkthrough. Results can also depend on earlier choices.
const goodExamples={
  '601_13_01#0':0,'601_14_01#0':0,'602_13_02#1':0,'602_14_02#0':0,
  '603_13_03#0':1,'603_14_03#0':1,'604_33_04#0':1,'604_34_04#0':1,
  '605_14_05#0':0,'606_13_50#1':0,'606_13_23#0':0,'607_14_24#0':0
};
const specific={
  'day03_01b':'探望或上学','day03_01c2':'午餐选择','day02_01a':'加油对象','day04_03':'同行对象',
  'day03_YOSHINO0':'四糸乃 · 调查','day03_KURUMI3':'狂三 · 邀约',
  '013_05_90':'对话对象','016_03_00':'帮忙对象','018_01_00':'班级选择','019_02_91':'向谁求助 A',
  '019_02_92':'向谁求助 B','023_02_00':'合唱对象','606_20_00':'八舞 · 回想选择',
  '901_01_01':'上学前的对话','902_03_01':'约会后对话','903_02_01':'第三次选择','904_02_01':'最终选择'
};
const stem=n=>n.id.slice(4).split('#')[0];
function nodeName(n){
  if(n.game===1&&n.map)return '6/'+(25+Number(stem(n)[4]))+' · '+n.title;
  if(stem(n)==='903_01_01')return n.id.endsWith('#0')?'第一次选择':'第二次选择';
  if(stem(n)==='606_13_23')return '八舞 · 夕弦';
  if(stem(n)==='606_13_50')return n.id.endsWith('#0')?'八舞 · 两人之间':'八舞 · 耶俱矢';
  return specific[stem(n)]||n.title;
}
function consequence(n,i){
  const s=stem(n);
  if(n.game===1){
    if(earlyEnds[s]?.includes(i))return '独立 BE';
    if(/^day07_/.test(s))return i?'角色好结局':'FLAG END · 解锁条件之一';
    if(s==='day04_03')return '同行剧情 · '+['十香','四糸乃','琴里','折纸','狂三'][i];
    if(s==='day06_RINNE1b')return '凛祢真结局';
  }
  if(n.game===2){
    if(n.items[i].endingPoint!==undefined)return '结局 +'+n.items[i].endingPoint;
    const good=goodExamples[n.id.slice(4)];
    if(good!==undefined&&i<2)return good===i?'好结局走法示例':'普通结局走法示例';
    if(s==='608_11_21')return i?'回到共通线':'进入或守线';
    if(s==='606_13_50'&&n.id.endsWith('#0'))return i?'夕弦线':'耶俱矢线';
  }
  if(n.game===3){
    if(s==='903_02_01')return i?'独立 BE':'进入第 4 天';
    if(s==='904_02_01')return i?'按第 2、3 天选择分流':'真结局';
  }
  return '';
}
let plan=null,overviewPlan=null,zoom=1,dx=0,dy=0,autoView=true;
const stage=$('stage'),world=$('world');
const overviewDialog=$('overviewDialog'),overviewStage=$('overviewStage');
const svgNS='http://www.w3.org/2000/svg';
function diagram(w,h){
  const items=[],paths=[];
  function box(x,y,title,sub='',kind='',ids=[],width=154,height=50,who=''){
    if(typeof ids==='string')ids=[ids];
    ids=[...new Set(ids)];
    for(const id of ids)if(!lookup.has(id))throw Error('未找到节点 '+id);
    const item={x,y,title,sub,kind,ids,width,height,who};
    items.push(item);return item;
  }
  function label(x,y,text,sub='',kind=''){return box(x,y,text,sub,'label '+kind,[],x===64?104:Math.max(145,text.length*17),sub?42:23)}
  function band(x,y,width,height){box(x,y,'','','band',[],width,height)}
  function link(a,b,style='',who='',side=false){
    let x=a.x,y=a.y+a.height/2,X=b.x,Y=b.y-b.height/2;
    let d;
    if(side){
      const sign=Math.sign(X-x);
      x+=sign*a.width/2;X-=sign*b.width/2;y=a.y;Y=b.y;
      d='M'+x+' '+y+'H'+X;
    }else if(x===X)d='M'+x+' '+y+'V'+Y;
    else{
      const mid=(y+Y)/2, r=Math.min(10,Math.abs(Y-y)/2,Math.abs(X-x)/2), dir=Math.sign(X-x);
      d='M'+x+' '+y+'V'+(mid-r)+'Q'+x+' '+mid+' '+(x+dir*r)+' '+mid+'H'+(X-dir*r)+'Q'+X+' '+mid+' '+X+' '+(mid+r)+'V'+Y
    }
    paths.push({a,b,d,style,who,side})
  }
  function split(a,row,style=''){for(const b of row)link(a,b,style,b.who)}
  function join(row,b,style=''){for(const a of row)link(a,b,style,a.who)}
  // A navigation target does not make a date label a save or checkpoint node.
  function date(y,d,sub='',target){label(64,y,d,sub,'date').target=target}
  function role(x,y,name,sub,ids,width=148,title=name){
    return box(x,y,title,sub,'role',ids,width,49,name)
  }
  function middle(y,text,ids=[],sub='',type='hub',x=530,width=222){
    return box(x,y,text,sub,type,ids,width,sub?50:36);
  }
  function end(x,y,t,sub,good,id,w,who){
    return box(x,y,t,sub,'tiny '+good,id,w,sub?43:32,who)
  }
  return {w,h,items,paths,box,link,label,date,split,join,role,middle,end,band};
}
function mapEvents(map,who){
  return lookup.get(map).items.filter(v=>v.text.endsWith(' · '+who))
}
// Map place result cards may not have a menu node (for example a direct scene
// after choosing a location). They use their own place identity and must never
// inherit the parent map node's id for checkpoint badges.
function planNodeIds(p){
  if(Array.isArray(p?.ids)&&p.ids.length)return p.ids;
  if(p?.placeCard&&Array.isArray(p.placeMaps))return p.placeMaps;
  return []
}
function eventMenus(map,who){
  return mapEvents(map,who).flatMap(v=>{
    if(!v.to)return [];
    const n=lookup.get(v.to);
    return nodes.filter(k=>stem(k)===stem(n)&&k.game===n.game).map(k=>k.id)
  })
}
function firstAtlas(detail){
  const g=diagram(1200,0),{date,role,middle,box,link,label,split,join,end,band}=g;
  const xs=[194,362,530,698,866],special=1070;
  const rinne=(y,t,s,ids)=>box(special,y,t,s,'special',ids,185,50,'凛祢');
  const branch=(y,head,ids,sub='')=>middle(y,head,ids,sub,'choice');
  let y=38;
  date(y,'序章','共通线',id1('start01'));
  let prev=middle(y,'序章 · 开始游戏',detail?id1('start01'):[id1('start01'),id1('start02')]);
  label(845,y,'首轮可攻略','十香 / 折纸 / 四糸乃');
  label(special,y,'后续周目','狂三 / 琴里 / 凛祢');
  if(detail){
    const talk=branch(y+=70,'序章对话',id1('start02'),'继续序章时出现');
    link(prev,talk,'conditional');prev=talk;
  }
  let side;
  for(let d=1;d<=4;d++){
    const maps=[firstMap(d,1),firstMap(d,2)];
    const who=d<=2?scoreCast[1]:firstCast;
    let intro;
    if(d===1)intro=detail?null:prev;
    if(d===2){
      const shared=middle(y+=detail?82:72,'6/26 · 地图 2 后的共通剧情','1st/day01_02#scene','','scene-card',530,detail?222:268);
      join(prev,shared);prev=shared
    }
    if(d===2||d===3){
      const ids=d===2?[id1('day02_01a')]:[id1('day03_01b'),id1('day03_YOSHINO0'),id1('day03_01c2')];
      intro=branch(y+=detail?86:68,d===2?'共通 · 加油对象':'共通 · 探望与午餐',detail?ids[0]:ids);
      if(Array.isArray(prev))join(prev,intro);else link(prev,intro);
      if(d===3&&detail){
        const extra=role(251,y+=80,'四糸乃','探望后的调查',ids[1]);
        link(intro,extra,'conditional');
        const lunch=branch(y+=74,'午餐选择',ids[2]);
        link(intro,lunch,'conditional');link(extra,lunch,'conditional');intro=lunch
      }
      prev=intro;
      if(d===2){
        const source=lookup.get(ids[0]);
        y+=detail?86:78;
        const visits=source.items.map((option,j)=>{
          const dest=lookup.get(option.to);
          const visit=box(336+j*194,y,String.fromCharCode(65+j)+' · '+dest.title,
            '','role scene-card',[dest.id],176,49,['十香','折纸','凛祢'][j]);
          visit.answer=[source.id,j];return visit
        });
        split(intro,visits);
        prev=middle(y+=detail?80:65,'加油后汇合','1st/day02_01b#scene','','scene-card');
        join(visits,prev);
      }
    }
    if(d===4&&!detail){
      const j=middle(y+=59,'约会事件汇合',[],'','ghost',530,150);
      j.target=maps[0];
      join(prev,j);prev=j;
    }
    const rowAt=detail?2:1;
    for(let i=0;i<rowAt;i++){
      const map=maps[i];
      if(detail){
        const gate=middle(y+=83,nodeName(lookup.get(map))+' · 选择地点',map);
        if(Array.isArray(prev))join(prev,gate);else link(prev,gate);
        prev=gate;
      }
      const collection=detail?[map]:maps;
      y+=detail?84:68;
      if(detail)box(64,y,nodeName(lookup.get(map)),'','label map-name',[],66,23);
      else{
        date(y-14,'6 / '+(25+d),'',map);
        box(64,y+16,'两张地图','','choice tiny',maps,96,27)
      }
      const row=[];
      for(const [col,a] of who.entries()){
        const places=collection.flatMap(k=>mapEvents(k,a).map(v=>v.text.split(' · ')[0]));
        if(!places.length)continue;
        const ids=collection.flatMap(k=>eventMenus(k,a));
        const refs=collection.filter(k=>mapEvents(k,a).length);
        if(d===3&&a==='狂三'&&!detail)ids.push(id1('day03_KURUMI3'));
        const text=[...new Set(places)].join(' / ').replace('物理准备室 / 校门口 / 高台','物理准备室等 3 处');
        const cardIds=detail&&ids.length>1?ids.slice(0,1):ids;
        const p=role(xs[col]??special,y,a,text,cardIds,152);
        p.placeMaps=refs;
        if(!cardIds.length){
          p.placeCard=true;
          p.placeId=(refs[0]||collection[0]?.id||'map')+'@place:'+a;
        }
        if(d===4)p.check='rank'+col;
        if(text.length>10)p.kind+=' long';
        if(!ids.length)p.kind+=' place';
        row.push(p);
      }
      split(prev,row);prev=row;
      if(d===2&&i===rowAt-1)side=row.find(a=>a.who==='凛祢');
      if(detail&&d===3){
        y+=78;
        const follow=i?role(xs[0],y,'十香','荡秋千后',id1('day03_TOUKA2',1)):
          role(xs[1],y,'折纸','出声叫她后',id1('day03_ORIGAMI1',1));
        follow.answer=[follow.ids[0].replace('#1','#0'),0];
        const merge=middle(y,i?'日末汇合':'其他分支',[],'','ghost',530,140);
        join(row,merge);link(row.find(p=>p.who===follow.who),follow,'conditional');
        prev=[merge,follow];
        if(i){
          const invite=role(xs[4],y,'狂三','邀约 · 条件事件',id1('day03_KURUMI3'));
          link(row.find(a=>a.who==='狂三'),invite,'conditional');prev.push(invite)
        }
      }
    }
  }
  const choice=middle(y+=detail?95:72,'◇ 同行对象 · 仍可分流',id1('day04_03'),'候选人受前期约会影响','gate',530,265);
  join(prev,choice);date(y,'6 / 29','路线选择',choice.ids[0]);
  const early=side.y+(detail?210:107);
  const r1=rinne(early,'凛祢线 · 6 / 28',unlockInfo.rinne.label,id1('day03_RINNE1'));
  r1.check='rinne';
  link(side,r1,'conditional','凛祢');
  const r2=rinne(y,'凛祢 · 6 / 30','约会的选择',id1('day05_RINNE1'));
  link(r1,r2,'special','凛祢');
  if(detail){
    const m=middle(y+=85,'6 / 30 · 路线判定',firstMap(5,2),'需衔接 6 / 29 的对应约会','gate',530,250);
    link(choice,m);
    const commonBe=end(1002,y,'共通坏结局','Memory 159','bad',[],104,'');
    commonBe.tip='未满足任何个人线时触发；1st/day05_02 与 1st/day04_02 的 >BAD-ENDルート都会置 0x8200[23]=1 并调用 MemoryOn(158)，真解锁 Memory 159';
    link(m,commonBe,'be','',true);
    const optional=firstCast.map((a,i)=>{
      const ids=eventMenus(firstMap(5,2),a);
      const locs=mapEvents(firstMap(5,2),a).map(k=>k.text.split(' · ')[0]);
      const p=role(xs[i],y+85,a,locs.join(' / '),ids.length?ids:firstMap(5,2),156);
      p.placeMaps=[firstMap(5,2)];p.lastMap=true;p.check='date'+i;return p
    });
    split(m,optional,'conditional');prev=optional;y+=85;
  }
  y+=detail?95:78;
  if(detail)date(y,'6 / 30','个人剧情');
  else{
    date(y-14,'6 / 30','',firstMap(5,2));
    box(64,y+16,'最后地图','','choice tiny',firstMap(5,2),96,27);
  }
  band(530,y,842,66);
  const individual=firstCast.map((a,i)=>{
    const id=id1('day05_'+codes[i]+'3');
    const ids=detail?[id]:[id,...eventMenus(firstMap(5,2),a).filter(v=>v.includes('day05'))];
    const p=role(xs[i],y,a,detail?'个人线 · 关键对话':lastStops[i],ids,152,a+'线');
    if(!detail)p.stops=[firstMap(4,i===1?2:1),firstMap(5,2)];
    p.check='route'+i;
    link(detail?prev[i]:choice,p,'route',a);
    return p
  });
  const r3=rinne(y,'凛祢 · 7 / 1','最后的决定',id1('day06_RINNE1b'));
  link(r2,r3,'special','凛祢');
  if(detail){
    date(y+=80,'7 / 1','个人剧情');
    individual.forEach((p,i)=>{
      const b=box(xs[i],y,firstCast[i]+' · 剧情继续','','ghost',[],145,34,firstCast[i]);
      link(p,b,'route',p.who);individual[i]=b
    })
  }
  date(y+=detail?80:72,'7 / 2','最终来电',id1('day07_'+codes[0]+'1'));
  const calls=firstCast.map((a,i)=>{
    const b=role(xs[i],y,a,'接 / 不接',id1('day07_'+codes[i]+'1'),146,a+' · 来电');
    b.walkthrough=true;
    link(individual[i],b,'route',a);return b
  });
  const r4=end(special,y,'真结局','选择「这样不行」','good',r3.ids,166,'凛祢');
  r4.answer=[r3.ids[0],1];
  link(r3,r4,'special','凛祢');
  date(y+=72,'结局','五条常规线',calls[0].ids[0]);
  calls.forEach((b,i)=>{
    const pair=[end(xs[i]-39,y,'好结局','不接','good',b.ids,73,b.who),
                end(xs[i]+39,y,'FLAG','接','flag',b.ids,73,b.who)];
    pair.forEach((p,j)=>p.answer=[b.ids[0],1-j]);
    split(b,pair);
  });
  const gallery=end(special,y,'IF 结局','回忆 205','flag',[],147,'凛祢');
  gallery.target=r3.ids[0];
  link(r4,gallery,'conditional');
  g.h=y+40;return g
}

function secondAtlas(detail){
  const g=diagram(1430,0),{date,role,middle,box,link,label,split,join,end,band}=g;
  const xs=secondCast.map((_,i)=>190+153*i),c=xs[3],special=1305;
  const main=(y,t,ids,sub='',kind='hub',w=216)=>middle(y,t,ids,sub,kind,c,w);
  let y=40;
  date(y,'序章','共通线',id2('001_00_00'));
  let prev=main(y,'序章 · 约会邀请',detail?id2('001_00_00'):[id2('001_00_00'),id2('003_01_00')]);
  box(243,y,'场景回想 · 序章','独立菜单','ghost',id2('004_10_00'),172,49);
  const specialStart=box(special,y,'◇ 或守鞠亚线入口',unlockInfo.maria.label,'special',id2('608_11_21'),178,50,'或守');
  specialStart.check='maria';
  link(prev,specialStart,'conditional','或守',true);
  if(detail){
    const invite=main(y+=78,'约会邀请',id2('003_01_00'),'可跳过序章','choice');
    link(prev,invite,'conditional');prev=invite;
  }
  const tasks=[
    ['对话对象',['013_05_90']],['帮忙对象',['016_03_00']],
    ['班级与求助',['018_01_00','019_02_91','019_02_92']],['合唱对象',['023_02_00']]
  ];
  for(const [i,map] of secondMaps.entries()){
    const [t,stems]=tasks[i],extra=stems.map(s=>id2(s));
    if(detail&&i>=2){
      const gate=main(y+=82,i===2?'班级选择':t,extra[0],'','choice');
      if(Array.isArray(prev))join(prev,gate);else link(prev,gate);
      if(i===2){
        const forks=[1,2].map(j=>box(c+(j===1?-138:138),y+73,j===1?'本班 · 向谁求助':'隔壁班 · 向谁求助','','choice',extra[j],194,40));
        split(gate,forks);prev=forks;y+=73
      }else prev=gate
    }
    const head=main(y+=detail?87:67,detail?'地图 · 选择约会对象':i<2?'地点选择 → '+t:t+' → 地点选择',
      detail?[map]:i<2?[map,...extra]:[...extra,map],'','choice',236);
    if(Array.isArray(prev))join(prev,head);else link(prev,head);
    date(y,'第 '+(i+1)+' 天','共通线',head.ids[0]);
    y+=detail?83:66;
    prev=secondCast.map((a,j)=>{
      const ids=eventMenus(map,a),loc=mapEvents(map,a)[0].text.split(' · ')[0];
      const p=role(xs[j],y,a,loc,ids,134);
      p.placeMaps=[map];return p
    });
    split(head,prev);
    if(detail&&i<2){
      const after=main(y+=79,t,extra,'可重复选择','choice');
      join(prev,after);prev=after;
    }
  }
  const gate=main(y+=detail?94:78,'◇ 第 4 天结束 · 路线判定',[],'汇总前四天的选择','gate',258);
  join(prev,gate);
  const fail=end(937,y,'未进入角色路线','独立 BE','bad',[],169,'');
  gate.target=fail.target=secondMaps.at(-1);
  fail.check='fail';
  fail.tip='独立 BE：2nd/800_00_00（Bad end） · 不进入 Memory 159';
  link(gate,fail,'conditional','',true);
  const startY=y+81;
  band(c,startY,1076,67);
  const routeIds=secondCast.map((a,i)=>byGame(2).filter(n=>n.id.startsWith('2nd/60'+(i+1)+'_')&&stem(n)!=='606_20_00').map(n=>n.id));
  date(startY,'个人线','按角色分流',routeIds[0][0]);
  const routes=secondCast.map((a,i)=>{
    const ids=routeIds[i];
    const roleIds=i===5?[id2('606_11_50'),id2('606_13_50')]:ids;
    const row=role(xs[i],startY,a,detail?'选择 01':i===5?'姐妹分支':ids.length+' 组选项',detail?roleIds[0]:roleIds,137,a+'线');
    row.check='route'+i;
    link(gate,row,'route',a);return row
  });
  if(detail){
    for(let i=0;i<7;i++){
      if(i===5)continue;
      const ids=routeIds[i],who=secondCast[i];
      for(let j=1;j<ids.length;j++){
        const p=role(xs[i],startY+78*j,who,lookup.get(ids[j]).items.length+' 个选项',ids[j],135,who+' · '+String(j+1).padStart(2,'0'));
        link(routes[i],p,'route',who);routes[i]=p
      }
    }
    const twin=role(xs[5],startY+78,'八舞','选择对象',id2('606_13_50'),136);
    link(routes[5],twin,'route','八舞');routes[5]=twin;
  }
  const twinY=routes[5].y+73;
  const sisters=['耶俱矢','夕弦'].map((a,i)=>box(xs[5]+(i?38:-38),twinY,a,'','tiny role',i?id2('606_13_23'):id2('606_13_50',1),72,36,'八舞'));
  split(routes[5],sisters);
  const finishY=detail?startY+78*7:startY+142;
  date(finishY,'结局','各线独立',routeIds[0].at(-1));
  routes.forEach((p,i)=>{
    if(i===5){
      sisters.forEach((s,j)=>{
        const b=end(s.x,finishY,'好 / 普通',j?'夕弦':'耶俱矢','good',s.ids,72,'八舞');
        b.check='twin'+j;
        link(s,b,'route','八舞')
      });return
    }
    const limit=endingMenus[i][0]?.endingThreshold;
    const pair=['好结局','普通'].map((t,j)=>end(p.x+(j?35:-35),finishY,t,
      limit?(j?'低于 ':'至少 ')+limit+' 分':'',j?'flag':'good',routeIds[i].slice(-2),65,p.who));
    pair[0].check='good'+i;pair[1].check='normal'+i;
    split(p,pair);
  });
  const replay=box(xs[5],finishY+54,'八舞 · 回想菜单','','ghost tiny',id2('606_20_00'),144,33);
  const specialIds=byGame(2).filter(n=>n.chapter==='或守路线').map(n=>n.id).slice(1);
  const groups=detail?specialIds.map(id=>[id]):[specialIds.slice(0,2),specialIds.slice(2,4),specialIds.slice(4,5),specialIds.slice(5)];
  let last=specialStart;
  for(const [i,ids] of groups.entries()){
    const day=[1,2,3,3,4,5,5,5,5][i];
    const next=box(special,Math.round(40+(finishY-40)*(i+1)/(groups.length+1)),detail?'或守 · 第 '+day+' 天':['或守 · 第 1 至 2 天','或守 · 第 3 天','或守 · 第 4 天','或守 · 第 5 天'][i],
      detail?nodeName(lookup.get(ids[0])):ids.length+' 组选项','special',ids,178,50,'或守');
    link(last,next,'special','或守');last=next
  }
  const fin=end(special,finishY,'鞠亚结局','或守线终章','good',specialIds.slice(-4),160,'或守');
  link(last,fin,'special','或守');
  g.h=replay.y+33;return g
}

function thirdAtlas(detail){
  const g=diagram(1160,0),{date,box,link,label,split,join,end,band}=g;
  const a=id3('901_01_01'),b=id3('902_03_01'),m1=id3('901_03_00'),m2=id3('902_02_99');
  const first=id3('903_01_01'),second=id3('903_01_01',1),third=id3('903_02_01'),last=id3('904_02_01');
  const c=563;
  const main=(y,t,id,sub='',k='hub')=>box(c,y,t,sub,k,id,246,sub?50:38);
  let y=38;
  date(y,'第 1 天','共同剧情',a);
  let prev=main(y,'开场对话',a);
  for(const [i,id] of [m1,m2].entries()){
    const gate=main(y+=detail?80:65,'第 '+(i+1)+' 天 · 地图',id,'','choice');
    link(prev,gate);
    if(i===1)date(y,'第 2 天','共同剧情',id);
    const which=i?[1,4,6,7,8]:[1,2,4,5,6];
    const characters=i?['折纸','夕弦与美九','四糸乃与琴里','十香','狂三与耶俱矢']:['四糸乃与耶俱矢','夕弦与十香','鞠亚与凛祢','折纸与狂三','琴里与美九'];
    const row=which.map((j,k)=>{
      const p=box(c+(k-2)*179,y+(detail?83:65),characters[k],displayText(lookup.get(id).items[j].text),'',id,159,48);
      p.place=j;p.placeMaps=[id];return p
    });
    split(gate,row);
    y+=detail?164:125;
    prev=main(y,i?'第 2 天 · 对话':'回到共同剧情',i?b:[],'',i?'choice':'ghost');
    if(!i)prev.target=m2;
    join(row,prev)
  }
  date(y+=detail?96:75,'第 3 天','结局条件',first);
  const q1=main(y,'第一次选择',first,'A / B · 影响最终分流','choice');
  link(prev,q1);
  const q2=main(y+=detail?88:72,'第二次选择',second,'A / B · 影响最终分流','choice');
  link(q1,q2);
  const q3=main(y+=detail?88:72,'第三次选择',third,'A 继续　/　B 提前结束','gate');
  q3.walkthrough=true;
  link(q2,q3);
  const stop=end(941,y,'独立 BE','第三次选 B','bad',third,165,'');
  stop.answer=[third,1];
  stop.tip='独立 BE：3rd/903_03_01（第三次选 B） · 不进入 Memory 159';
  link(q3,stop,'conditional','',true);
  date(y+=detail?90:76,'第 4 天','最终分歧',last);
  const q4=main(y,'最后的选择',last,'A 真结局　/　B 按计数分流','gate');
  link(q3,q4);
  const ids=[first,second,third,last];
  const ways=[['真结局','B · B · A · A · A'],['或守结局','B · B · A · A · B'],['鞠奈结局','B · B · B · A · B'],['凛绪与凛祢','B · A · B · A · B']];
  y+=detail?110:82;
  const row=ways.map(([t,s],i)=>box(222+i*229,y,t,s,i?'flag':'good',ids,185,54));
  row.forEach(p=>{p.walkthrough=true;p.target=last});
  row[1].check='end1';row[2].check='end0';row[3].check='end2';
  split(q4,row);
  label(c,y+52,'字母从第 2 天末对话算起，最终选 B 时按结局计数分流');
  g.h=y+82;return g
}

function decorate(){
  if(!plan)return;
  const evidence=currentEvidence();
  decorateAtlas(plan,evidence);
  if(overviewDialog.open){
    if(overviewPlan?.game!==plan.game)overviewDialog.close();
    else decorateAtlas(overviewPlan,evidence)
  }
}
function decorateAtlas(plan,evidence){
  // Several event cards can share a map ID. Keep the visual selection local
  // to this layout so save positions still use the canonical map card.
  if(!planNodeIds(plan.chosen).includes(current)&&plan.chosen?.target!==current)plan.chosen=positionOf(current,plan);
  const a=$('actor').value;
  const roundFlags=view==='guide'?roundGateFlags(activeSave()):null;
  const route=view==='guide'&&plan.detail?derivedRouteFocus(evidence):null;
  const hasRoute=!!route?.active;
  plan.root.classList.toggle('has-route',hasRoute);
  const saveNode=activeSave()?.nodeId;
  const saveCard=saveNode&&positionOf(saveNode,plan);
  for(const p of plan.items){
    const b=p.el;
    b.classList.toggle('chosen',p===plan.chosen);
    if(!p.ids.length&&!p.placeCard)continue;
    paintCaption(p);
    b.querySelectorAll('.via').forEach(e=>e.remove());
    const includesChoice=(id,i)=>{
      const n=lookup.get(id);
      if(p.kind.includes('good')||p.kind.includes('flag')||p.kind.includes('bad'))return false;
      if(p.place!==undefined)return i===p.place;
      return !n.map||!p.who||n.items[i].actor===p.who
    };
    const confirmed=p.places?.some(({id,i})=>evidence.has(id+':'+i))||
      planNodeIds(p).some(id=>lookup.get(id).items.some((_,i)=>includesChoice(id,i)&&evidence.has(id+':'+i)));
    if(view!=='trial'&&!p.inline){
      if(confirmed){
        const tag=el('span','via from-save','●');
        tag.title=evidenceLabel(activeSave());
        b.append(tag)
      }
    }
    b.classList.toggle('dim',!!(a&&p.who&&p.who!==a&&p!==plan.chosen));
    b.classList.toggle('highlight',!!a&&p.who===a);
    if(view==='guide'){
      // Consistency guard: the current baseline save's own node, or a card whose
      // upstream choice the save has already confirmed, must never be greyed out.
      const exempt=p===saveCard||confirmed;
      const why=exempt?'':cardRoundLock(p,roundFlags);
      b.classList.toggle('ruledout',!!why);
      if(why){
        b.dataset.roundLock='1';
        if(p.inline){if(b.title!==why)b.title=why}
        else b.title=[p.originalTitle||'',why].filter(Boolean).join('\n')
      }else if(b.dataset.roundLock){
        delete b.dataset.roundLock;
        if(p.inline)b.removeAttribute('title');
        else if(p.originalTitle)b.title=p.originalTitle
      }
    }
    b.classList.toggle('route-sibling',!!(hasRoute&&route.cards.has(p)&&!b.classList.contains('ruledout')));
  }
  for(const edge of plan.paths){
    const lockedEdge=roundFlags&&((edge.a.el&&edge.a.el.classList.contains('ruledout'))||(edge.b.el&&edge.b.el.classList.contains('ruledout')));
    const actorOff=!!(a&&edge.who&&a!==edge.who),actorOn=!!(a&&edge.who===a);
    const derived=hasRoute&&!lockedEdge&&!actorOff&&route.edges.has(edge);
    const faded=hasRoute&&!derived&&!actorOn;
    const cls=edge.el.classList;
    cls.toggle('wire-faded',faded);
    cls.toggle('wire-derived',derived);
    cls.toggle('wire-locked',!!lockedEdge);
    cls.toggle('wire-actor-off',actorOff);
    cls.toggle('wire-actor-on',actorOn);
    edge.el.style.removeProperty('opacity');
    edge.el.removeAttribute('stroke-width');
    if(edge.routeBase)edge.routeBase.classList.toggle('on',derived);
    if(edge.routeFlow)edge.routeFlow.classList.toggle('on',derived)
  }
  if(view==='trial'){
    if(plan.detail)paintTrial();
    else paintTrialCards(plan,stateFor(plan.game));
    return
  }
  if(plan.detail){
    paintGuideScores(activeSave());
    paintMarks(evidence)
  }
  markCurrentSave(plan);
  paintConditions(plan);
  if(!portable)paintCheckpoints(plan)
}
function positionOf(id,graph=plan){
  if(!graph)return;
  const choices=graph.items.filter(p=>planNodeIds(p).includes(id));
  if(lookup.get(id)?.map)return choices.find(p=>!p.who&&p.place===undefined)||choices[0];
  return choices.find(p=>!p.kind.includes('tiny'))||choices[0]
}
function drawAtlas(keepZoom=false){
  const game=selected().game;
  if(plan?.game===game){decorate();return}
  const people=chartCast[game];
  $('actor').hidden=!people.length;
  $('actor').replaceChildren(new Option('所有角色',''),...people.map(s=>new Option('突出 · '+s,s)));
  routeHovered=null;
  plan=mountAtlas(game,world);
  decorate();
  if(keepZoom)placeWorld();else resetView(false)
}
function mountAtlas(game,root){
  const detail=root===world;
  const plan=[null,firstAtlas,secondAtlas,thirdAtlas][game](detail);
  Object.assign(plan,{game,detail,root});
  if(detail)expandInline(plan);
  const {w,h}=plan;
  root.style.width=w+'px';root.style.height=h+'px';
  const svg=document.createElementNS(svgNS,'svg');
  svg.setAttribute('width',w);svg.setAttribute('height',h);svg.setAttribute('aria-hidden','true');
  root.replaceChildren(svg);
  const focusLayer=document.createElementNS(svgNS,'g'),flowLayer=document.createElementNS(svgNS,'g');
  focusLayer.setAttribute('class','route-highlights');flowLayer.setAttribute('class','route-flows');
  for(const edge of plan.paths){
    const path=document.createElementNS(svgNS,'path');
    const tone=tones[actors.indexOf(edge.who)];
    const be=edge.style==='be';
    path.setAttribute('d',edge.d);path.setAttribute('fill','none');
    path.setAttribute('stroke',be?wires.be:tone?mix(tone):wires.main);
    path.setAttribute('class','wire');
    if(edge.style==='conditional'||be)path.setAttribute('stroke-dasharray',be?'5 4':'6 5');
    edge.el=path;svg.append(path);
    if(!detail)continue;
    const highlight=document.createElementNS(svgNS,'path');
    highlight.setAttribute('d',edge.d);highlight.setAttribute('fill','none');
    highlight.setAttribute('stroke',tone||wires.highlight);
    highlight.setAttribute('stroke-width','3');
    highlight.setAttribute('stroke-linecap','round');highlight.setAttribute('stroke-linejoin','round');
    highlight.setAttribute('class','route-highlight');
    const flow=document.createElementNS(svgNS,'path');
    flow.setAttribute('d',edge.d);flow.setAttribute('fill','none');
    flow.setAttribute('stroke',wires.flow);flow.setAttribute('stroke-width','1.6');
    flow.setAttribute('stroke-linecap','round');flow.setAttribute('stroke-linejoin','round');
    flow.setAttribute('stroke-dasharray','7 15');flow.setAttribute('stroke-dashoffset','0');
    flow.setAttribute('class','route-flow');
    edge.routeBase=highlight;edge.routeFlow=flow;
    focusLayer.append(highlight);flowLayer.append(flow)
  }
  svg.append(focusLayer,flowLayer);
  for(const p of plan.items)p.routeEdges=[];
  for(const edge of plan.paths){
    edge.a.routeEdges?.push(edge);edge.b.routeEdges?.push(edge)
  }
  for(const p of plan.items){
    const {x,y,width,height,kind,title,sub,who}=p;
    // Keep each place's exact map option even when it has no menu. Captions,
    // round gates and navigation must all reference the same set of places.
    if(p.placeMaps)p.places=p.placeMaps.flatMap(id=>
      lookup.get(id).items.flatMap((item,i)=>
        (p.place!==undefined?i===p.place:item.actor===who)?[{id,i,item}]:[]));
    if(p.inline){
      const card=p.el;
      Object.assign(card.style,{left:(x-width/2)+'px',top:(y-height/2)+'px',width:width+'px',height:height+'px'});
      root.append(card);continue
    }
    const target=(!detail&&p.target)||planNodeIds(p)[0];
    const cls=kind.startsWith('label')?'flowlabel '+kind:kind==='band'?'band':'flowbox '+kind;
    const node=target?button('',cls,()=>detail?jumpOnAtlas(target):jumpFromOverview(p,target)):el('div',cls);
    p.el=node;
    node.style.left=(x-width/2)+'px';node.style.top=(y-height/2)+'px';
    node.style.width=width+'px';node.style.height=height+'px';
    if(kind.includes('role'))node.style.setProperty('--tone',tones[actors.indexOf(who)]);
    if(title)node.append(p.caption=el('span','',title));
    if(sub)node.append(p.subtitle=el('small','',sub));
    if(detail&&target)node.onfocus=()=>{if(node.matches(':focus-visible'))panTo(p,false)};
    if(p.tip){
      node.title=p.tip;
      node.setAttribute('aria-label',[title,sub,p.tip].filter(Boolean).join(' '))
    }
    root.append(node)
  }
  return plan
}
function mix(tone){return 'color-mix(in srgb,'+tone+' 55%,'+wires.mix+')'}
function fitScale(){return Math.min((stage.clientWidth-18)/plan.w,(stage.clientHeight-18)/plan.h)}
function placeWorld(){
  // Extend the usual pan limits just far enough to centre the requested card.
  const bound=(pos,frame,size,anchor)=>{
    const middle=(frame-size)/2, target=anchor==null?middle:frame/2-anchor*zoom;
    const min=size<frame?middle:frame-size-40, max=size<frame?middle:40;
    return Math.min(Math.max(max,target),Math.max(Math.min(min,target),pos))
  };
  dx=bound(dx,stage.clientWidth,plan.w*zoom,plan.centered?.x);
  dy=bound(dy,stage.clientHeight,plan.h*zoom,plan.centered?.y);
  world.style.transform='translate('+dx+'px,'+dy+'px) scale('+zoom+')';
  $('scale').textContent=Math.round(zoom*100)+'%';
}
function resetView(all){
  plan.centered=null;
  autoView=!all;
  zoom=all?fitScale():Math.max(.66,Math.min(1.15,(stage.clientWidth-12)/plan.w));
  dx=(stage.clientWidth-plan.w*zoom)/2;
  if(!all&&dx<0)dx=stage.clientWidth>960?4:stage.clientWidth/2-plan.w*zoom*.44;
  dy=8;placeWorld()
}
function scaleBy(amount,x=stage.clientWidth/2,y=stage.clientHeight/2){
  autoView=false;
  const z=Math.max(Math.min(.22,fitScale()),Math.min(3.2,zoom*amount));
  dx=x-(x-dx)*z/zoom;dy=y-(y-dy)*z/zoom;zoom=z;placeWorld()
}
function panTo(p,force){
  if(!p)return;
  const x=p.x*zoom+dx,y=p.y*zoom+dy;
  if(!force&&x>p.width*zoom/2&&x<stage.clientWidth-p.width*zoom/2&&y>p.height*zoom/2&&y<stage.clientHeight-p.height*zoom/2)return;
  plan.centered=p;
  dx=stage.clientWidth/2-p.x*zoom;dy=stage.clientHeight/2-p.y*zoom;placeWorld()
}
function locate(force,{keepZoom=false}={}){
  const autoFit=force&&!keepZoom;
  if(autoFit&&zoom<.88)scaleBy(.96/zoom);
  if(force)autoView=false;
  // Keep the three branches and their question together when the viewport fits.
  const cheer=id1('day02_01a');
  if(autoFit&&selected().game===1&&(current===cheer||selected().parents.includes(cheer))){
    const menu=positionOf(cheer),children=lookup.get(cheer).items.map(it=>positionOf(it.to));
    const left=Math.min(...children.map(p=>p.x-p.width/2));
    const right=Math.max(...children.map(p=>p.x+p.width/2));
    const top=menu.y-menu.height/2,bottom=Math.max(...children.map(p=>p.y+p.height/2));
    const fit=Math.min((stage.clientWidth-40)/(right-left),(stage.clientHeight-44)/(bottom-top));
    if(fit>=.72){
      if(zoom>fit)scaleBy(fit/zoom);
      panTo({x:(left+right)/2,y:(top+bottom)/2},true);
      return
    }
  }
  panTo(plan.chosen,force)
}
let routeHovered=null;
function routeCardFor(target){
  const box=target?.closest?.('.flowbox');
  return box&&plan?plan.items.find(p=>p.el===box)||null:null;
}
function setRouteHover(item){
  if(routeHovered===item)return;
  if(routeHovered)for(const edge of routeHovered.routeEdges||[])edge.el.classList.remove('wire-hover');
  routeHovered=item;
  if(item)for(const edge of item.routeEdges||[])edge.el.classList.add('wire-hover')
}
world.addEventListener('pointerover',e=>{
  const item=routeCardFor(e.target);
  if(item===routeHovered)return;
  setRouteHover(item)
});
world.addEventListener('pointerout',e=>{
  if(!routeHovered)return;
  const next=routeCardFor(e.relatedTarget);
  if(next!==routeHovered)setRouteHover(next)
});
world.addEventListener('focusin',e=>{
  const item=routeCardFor(e.target);
  if(item)setRouteHover(item)
});
world.addEventListener('focusout',e=>{
  if(!routeHovered)return;
  const next=routeCardFor(e.relatedTarget);
  if(next!==routeHovered)setRouteHover(next)
});
$('actor').onchange=decorate;
function smoothPan(){
  if(matchMedia('(prefers-reduced-motion: reduce)').matches)return;
  world.classList.add('live-pan');
  clearTimeout(live.panTimer);
  live.panTimer=setTimeout(()=>world.classList.remove('live-pan'),200)
}
function jumpFromOverview(p,id){
  // A day can group two maps, and several cards can share a map ID.
  // Prefer the first visible place in story order. Date labels always use
  // their real destination instead of the decorative label on the main chart.
  let card;
  if(p.placeMaps){
    const map=p.places.find(v=>canShow(v.id,v.i))?.id||p.placeMaps[0];
    card=plan.items.find(q=>q.who===p.who&&q.place===p.place&&q.placeMaps?.includes(map));
    if(card)id=planNodeIds(card)[0]
  }else if(!p.kind.startsWith('label')&&(p.target||/(good|bad|flag)/.test(p.kind))){
    card=plan.items.find(q=>q.title===p.title&&q.who===p.who&&q.kind===p.kind&&
      (q.target===id||planNodeIds(q).includes(id)))
  }
  overviewDialog.close();
  stage.focus({preventScroll:true});
  smoothPan();
  jumpOnAtlas(id,card)
}
function fitOverview(){
  if(!overviewDialog.open||!overviewPlan)return;
  const {root,w,h}=overviewPlan;
  const scale=Math.min(overviewStage.clientWidth/w,overviewStage.clientHeight/h);
  root.style.transform='scale('+scale+')'
}
new ResizeObserver(fitOverview).observe(overviewStage);
$('overview').onclick=()=>{
  overviewPlan=mountAtlas(plan.game,$('overviewWorld'));
  overviewDialog.style.setProperty('--aspect',overviewPlan.w/overviewPlan.h);
  decorateAtlas(overviewPlan,currentEvidence());
  overviewDialog.showModal();
  fitOverview()
};
overviewDialog.onclick=e=>{
  if(e.target!==overviewDialog)return;
  const r=overviewDialog.getBoundingClientRect();
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)overviewDialog.close()
};
overviewDialog.onclose=()=>{
  if(overviewDialog.open)return;
  $('overviewWorld').replaceChildren();
  overviewPlan=null
};
$('fit').onclick=()=>resetView(true);
$('center').onclick=()=>locate(true,{keepZoom:true});
$('plus').onclick=()=>scaleBy(1.2);
$('minus').onclick=()=>scaleBy(1/1.2);
$('wide').onclick=()=>{
  const on=document.body.classList.toggle('wide');$('wide').textContent=on?'显示目录':'放大画布';
  resetView(false)
};
stage.addEventListener('wheel',e=>{
  e.preventDefault();
  if(!e.ctrlKey&&!e.metaKey){
    dx-=e.shiftKey?e.deltaY:e.deltaX;dy-=e.shiftKey?0:e.deltaY;autoView=false;placeWorld();return
  }
  const r=stage.getBoundingClientRect();
  scaleBy(Math.exp(-Math.sign(e.deltaY)*Math.min(.2,Math.abs(e.deltaY)*.0018)),e.clientX-r.left,e.clientY-r.top)
},{passive:false});
const pointers=new Map();
let dragged=false;
stage.addEventListener('pointerdown',e=>{
  if(e.button!==0)return;
  if(!pointers.size)dragged=false;
  pointers.set(e.pointerId,{x:e.clientX,y:e.clientY})
});
stage.addEventListener('pointermove',e=>{
  const p=pointers.get(e.pointerId);if(!p)return;
  const ax=e.clientX-p.x,ay=e.clientY-p.y;
  if(!dragged&&Math.hypot(ax,ay)<4)return;
  if(!stage.hasPointerCapture(e.pointerId))stage.setPointerCapture(e.pointerId);
  dragged=true;autoView=false;stage.classList.add('dragging');
  const q=[...pointers.values()].find(v=>v!==p);
  if(q){
    const r=stage.getBoundingClientRect(),a=Math.hypot(p.x-q.x,p.y-q.y),b=Math.hypot(e.clientX-q.x,e.clientY-q.y);
    if(a>5&&b>5)scaleBy(b/a,(q.x+p.x)/2-r.left,(q.y+p.y)/2-r.top)
  }
  dx+=ax/(q?2:1);dy+=ay/(q?2:1);placeWorld();
  p.x=e.clientX;p.y=e.clientY;
});
function releasePointer(e){
  pointers.delete(e.pointerId);
  if(!pointers.size)stage.classList.remove('dragging')
}
window.addEventListener('pointerup',releasePointer);
window.addEventListener('pointercancel',releasePointer);
stage.addEventListener('click',e=>{if(dragged&&e.detail)e.stopPropagation()},true);
stage.addEventListener('keydown',e=>{
  const step={ArrowLeft:[62,0],ArrowRight:[-62,0],ArrowUp:[0,62],ArrowDown:[0,-62]}[e.key];
  if(step){e.preventDefault();autoView=false;dx+=step[0];dy+=step[1];placeWorld()}
  if(e.key==='+'||e.key==='=')scaleBy(1.2);
  if(e.key==='-')scaleBy(1/1.2)
});
new ResizeObserver(()=>{
  if(!plan)return;
  if(autoView)resetView(false);
  else {locate(false);placeWorld()}
}).observe(stage);
