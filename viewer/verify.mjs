#!/usr/bin/env node
// Usage: node viewer/verify.mjs viewer.html out_dir [--subject subject.json] [--build build.json]
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {join, resolve, dirname, basename} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {launch} from './review-utils.mjs';

const {values,positionals}=parseArgs({options:{subject:{type:'string'},build:{type:'string'}},allowPositionals:true});
if(positionals.length!==2)throw Error('Usage: node viewer/verify.mjs viewer.html out_dir [--subject subject.json] [--build build.json]');
const file=resolve(positionals[0]),url=pathToFileURL(file), output=resolve(positionals[1]);
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
const project=dirname(dirname(fileURLToPath(import.meta.url)));
const subject=read(resolve(values.subject||join(project,'subject.json')));
const manifest=values.build?read(resolve(values.build)):null;
const hash=async p=>{const h=createHash('sha256');for await(const b of fs.createReadStream(p))h.update(b);return h.digest('hex');};
const digest=await hash(file);
if(manifest)assert.equal(digest,manifest.output.sha256,'Viewer HTML hash disagrees with build manifest');
assert(!fs.existsSync(output),'Choose a fresh verification output directory');
fs.mkdirSync(output,{recursive:true});
const result={file:basename(file),sha256:digest,tool:'Chromium headless shell',offline:true,ok:false,checks:[],shots:[],errors:[],requests:[],warnings:[]};
const check=s=>{result.checks.push(s);console.log('OK:',s);};
const degree=Math.PI/180;
const wrap=a=>((a+180)%360+360)%360-180;
function close(a,b,key='',eps=1e-6){
  if(Array.isArray(a)){
    assert.equal(a.length,b.length,key);
    a.forEach((v,i)=>close(v,b[i],key+'['+i+']',eps));
  }else assert(Math.abs(a-b)<eps,key+': '+String(a)+' != '+String(b));
}
const sameCamera=(a,b)=>{for(const prop of ['radius','position','direction','target','span','pan','pitch','focus','windowOffset','effectiveHeight','fov','aspect'])close(a[prop],b[prop],prop);};
function camera(q,expected,angle,pitch){
  const c=subject.camera;
  assert.equal(q.key,expected.key||'front');
  close(q.target,c.pivot,'pivot');
  close(q.focus,expected.center,'center');
  close(q.span,expected.span,'span');close(q.radius,c.radius,'radius');
  close(q.pitch,pitch,'pitch');close(wrap(q.yaw-angle),0,'yaw');
  const t=(angle+c.front_yaw)*degree, p=pitch*degree;
  const b=[Math.sin(t)*Math.cos(p),Math.sin(p),Math.cos(t)*Math.cos(p)];
  const right=[Math.cos(t),0,-Math.sin(t)];
  const up=[-Math.sin(t)*Math.sin(p),Math.cos(p),-Math.cos(t)*Math.sin(p)];
  const d=expected.center.map((v,i)=>v-c.pivot[i]);
  const dot=v=>d.reduce((sum,n,i)=>sum+n*v[i],0);
  close(q.position,c.pivot.map((v,i)=>v+c.radius*b[i]),'eye');
  close(q.direction,b.map(x=>-x),'axis');
  close(q.windowOffset,[dot(right),dot(up)].map(x=>x/(1-dot(b)/c.radius)),'optical offset');
  close(q.projected.slice(0,2),[0,0],'projected center');
  close(q.fov,2*Math.atan(q.effectiveHeight/(2*c.radius))/degree,'FOV');
}
let python;
function pythonBin(){
  if(python)return python;
  for(const c of [process.env.PYTHON,'python3','python'].filter(Boolean)){
    try{execFileSync(c,['-c','import PIL'],{stdio:'ignore'});return python=c;}catch{}
  }
  throw Error('Python with Pillow not found; set PYTHON to your interpreter.');
}
function imageMetrics(a,b,bg){
  const py=String.raw`
from PIL import Image,ImageChops,ImageStat
import json,sys
a,b=[Image.open(p).convert('RGB') for p in sys.argv[1:3]]
d=ImageChops.difference(a,b)
base=Image.new('RGB',a.size,sys.argv[3])
fg=ImageChops.difference(a,base).convert('L').point(lambda x:255 if x>24 else 0)
print(json.dumps(dict(maxDiff=max(v for _,v in d.getextrema()),meanDiff=sum(ImageStat.Stat(d).mean)/3,foreground=fg.histogram()[255])))
`;
  return JSON.parse(execFileSync(pythonBin(),['-c',py,a,b,bg],{encoding:'utf8'}));
}
let browser;
try{
  browser=await launch();
  result.browser=browser.version();
  const context=await browser.newContext({offline:true,serviceWorkers:'block',locale:'en-US',viewport:{width:1440,height:900},deviceScaleFactor:1,reducedMotion:'reduce'});
  context.on('request',req=>{
    if(!req.url().startsWith('blob:')&&!req.url().startsWith('data:')&&req.url().split('#')[0]!==url.href)result.requests.push(req.url().slice(0,180));
  });
  const page=await context.newPage();
  page.setDefaultTimeout(9000);
  page.on('console',msg=>{
    if(msg.type()==='error')result.errors.push(msg.text().slice(0,350));
    if(msg.type()==='warning')result.warnings.push(msg.text().slice(0,350));
  });
  page.on('pageerror',err=>result.errors.push(String(err).slice(0,350)));
  const load=async hash=>{
    await page.goto(url.href+hash,{waitUntil:'load',timeout:120000});
    await page.waitForFunction(()=>document.body.dataset.ready||document.body.dataset.error,null,{timeout:90000});
    assert.equal(await page.getAttribute('body','data-ready'),'true',result.errors.join(' / '));
  };
  await load('');
  const shot=async()=>page.locator('#stage').evaluate(el=>JSON.parse(el.dataset.shot));
  const config=await page.locator('#config').evaluate(el=>JSON.parse(el.textContent));
  const c=subject.camera,details=c.details||[],dual=config.models.length===2;
  assert.equal(config.source.sha256,subject.source_sha256);
  assert.equal(config.task,subject.task);
  if(manifest)assert.deepEqual(config,manifest.config);
  result.models=config.models;
  result.task=config.task;
  const click=s=>page.locator(s).click(), press=k=>page.keyboard.press(k);
  const snap=async label=>{
    await page.screenshot({path:join(output,label+'.jpg'),type:'jpeg',quality:92});
    result.shots.push({image:label+'.jpg',viewport:page.viewportSize(),...await shot()});
  };
  const idle=()=>page.waitForFunction(()=>JSON.parse(document.querySelector('#stage').dataset.shot).mode==='');
  const settle=async()=>{await idle();await page.waitForTimeout(400);};
  const shape=async()=>{
    const o=await page.evaluate(()=>{
      const visible=e=>e.getClientRects().length>0;
      const items=[...document.querySelectorAll('h1,#detail,header button,#meter button,#focusName,#angles,#actions button,#views')].filter(visible);
      const checks=[];
      for(const [i,e] of items.entries()){
        const b=e.getBoundingClientRect(),name=e.id||e.nodeName;
        if(b.x<-.1||b.y<-.1||b.right>innerWidth+.1||b.bottom>innerHeight+.1)checks.push('overflow '+name);
        for(const other of items.slice(i+1)){
          const r=other.getBoundingClientRect();
          if(Math.min(b.right,r.right)-Math.max(b.x,r.x)>1&&Math.min(b.bottom,r.bottom)-Math.max(b.y,r.y)>1)checks.push('overlap '+name+' '+(other.id||other.nodeName));
        }
      }
      const el=document.querySelector('#views [aria-pressed=true]');
      const view=el.getBoundingClientRect(),box=el.parentElement.getBoundingClientRect();
      if(view.x<box.x-1||view.right>box.right+1||view.top<box.top-1||view.bottom>box.bottom+1)checks.push('active shot not scrolled into view');
      const stage=document.querySelector('#stage'),canvas=stage.querySelector('canvas');
      if(!canvas||canvas.width<=0||canvas.height<=0)checks.push('empty canvas');
      if(Math.abs(canvas.clientWidth-stage.clientWidth)>1||Math.abs(canvas.clientHeight-stage.clientHeight)>1)checks.push('stale canvas size');
      if(document.documentElement.scrollWidth>innerWidth||document.documentElement.scrollHeight>innerHeight)checks.push('document overflow');
      return checks;
    });
    assert.deepEqual(o,[],JSON.stringify(page.viewportSize())+' layout issue: '+o.join(', '));
  };
  await settle();await shape();
  const initial=await shot();
  camera(initial,c,0,c.pitch??0);
  assert.equal(initial.index,dual?1:0);
  assert.deepEqual(initial.visible,dual?[false,true]:[true]);
  assert.equal(await page.locator('#switch').isVisible(),dual);
  await snap('01-desktop');
  check('Front camera, default version, 1440x900 layout');
  await press('i');await page.waitForSelector('#original[open]');
  const src=await page.locator('#original img').evaluate(async img=>{
    await img.decode();
    const data=Uint8Array.from(atob(img.src.split(',')[1]),c=>c.charCodeAt(0));
    const h=await crypto.subtle.digest('SHA-256',data);
    return {hash:Array.from(new Uint8Array(h),x=>x.toString(16).padStart(2,'0')).join(''),size:[img.naturalWidth,img.naturalHeight]};
  });
  assert.deepEqual(src.size,config.source.size);
  assert.equal(src.hash,subject.source_sha256);
  result.source=src;
  await press('4');sameCamera(initial,await shot());await press('Escape');
  await click('#hint');assert(await page.isVisible('#help[open]'));await click('#help button');
  check('Source image dimensions, SHA-256 match, modal keyboard isolation');
  const fullscreen=await page.isVisible('#full');
  if(fullscreen){
    await click('#full');await page.waitForFunction(()=>!!document.fullscreenElement);
    await press('f');await page.waitForFunction(()=>!document.fullscreenElement);
    check('Fullscreen toggle');
  }else result.warnings.push('Fullscreen API unavailable in current headless environment');
  await press('4');camera(await shot(),{...c,key:'back'},180,c.pitch??0);
  await press('r');sameCamera(initial,await shot());
  if(new Set(c.pitches||[]).size>1){
    await click('#tilt');assert(Math.abs((await shot()).pitch-initial.pitch)>.0001);
    await click('#reset');
  }
  if(!c.yaws||c.yaws.length>1){
    await click('#next');assert(Math.abs(wrap((await shot()).yaw-initial.yaw))>.0001);
    await press('ArrowLeft');if(!c.yaws||c.yaws.includes(0))close(wrap((await shot()).yaw-initial.yaw),0);
    else await press('r');
  }
  check('Front/back, yaw stepping, pitch cycling, and reset');
  await press('Space');await page.waitForTimeout(450);
  const rotating=await shot();assert.equal(rotating.mode,'orbit');assert(Math.abs(rotating.yaw)>1);
  await click('#orbit');await idle();
  await press('p');assert((await shot()).points);await click('#points');assert(!(await shot()).points);
  await click('#reset');
  const box=await page.locator('#stage').boundingBox(),x=box.x+box.width/2,y=box.y+box.height/2;
  await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+84,y+29,{steps:8});await page.mouse.up();
  assert(Math.abs((await shot()).yaw)>1);
  await page.mouse.wheel(0,-155);await page.waitForTimeout(180);assert((await shot()).span<c.span);
  await page.mouse.move(x,y);await page.mouse.down({button:'right'});await page.mouse.move(x+57,y-28,{steps:4});await page.mouse.up({button:'right'});
  const user=await shot();assert(user.pan.every(n=>Math.abs(n)>.0001));
  if(dual){await click('#before');sameCamera(user,await shot());await press('b');sameCamera(user,await shot());}
  await press('r');sameCamera(initial,await shot());
  check('Auto-orbit, point cloud, drag orbit, wheel zoom, right-drag pan');
  const image=async name=>{
    await settle();
    const dest=join(output,name+'.png');
    await page.locator('#stage').screenshot({path:dest});
    return dest;
  };
  const b=await image(dual?'B':'single');
  const m=imageMetrics(b,b,config.bg);assert(m.foreground>150,'Front render appears blank');result.foreground=m.foreground;
  if(dual){
    await press('a');const a=await image('A');
    const switched=await shot();sameCamera(initial,switched);assert.deepEqual(switched.visible,[true,false]);
    await click('#after');const b2=await image('B-again');
    const returned=await shot();sameCamera(initial,returned);assert.deepEqual(returned.visible,[false,true]);
    result.difference=imageMetrics(a,b,config.bg);
    result.repeat=imageMetrics(b,b2,config.bg);
    assert(result.difference.foreground>150,'Model A render appears blank');
    assert(result.repeat.maxDiff<=2&&result.repeat.meanDiff<.01,'B->A->B still frame failed exact reproduction');
    if(!result.difference.maxDiff)result.warnings.push('Model A and B frontal renders are pixel-identical; check detail/back shots');
    check('Same-camera A/B toggle and exact B->A->B frame reproduction');
  }else{
    await press('b');sameCamera(initial,await shot());check('Single-model mode hides A/B controls');
  }
  if(config.sh>0){
    const highIndex=config.models.findLastIndex(m=>m.degree>=config.sh);
    if(highIndex!==initial.index)await press('a');
    const key=c.gloss_key??(details.some(v=>v.key==='outfit')?'outfit':'front');
    const id=/^(hand|shoe)[RL]$/.test(key)?key.slice(0,-1):key;
    await page.locator('#views button').evaluateAll((buttons,id)=>{
      const btn=buttons.find(b=>b.dataset.view===id);
      if(!btn)throw Error('Missing gloss test shot: '+id);
      btn.click();
    },id);
    await idle();
    if((await shot()).key!==key){await click('#side');await idle();}
    assert.equal((await shot()).key,key);
    const q=await shot();
    assert.equal(await page.getAttribute('body','data-sh'),String(config.sh));
    const on=await image('gloss-on');
    await click('#gloss');
    const off=await image('gloss-off');
    sameCamera(q,await shot());
    assert.equal(await page.getAttribute('body','data-sh'),'0');
    result.gloss=imageMetrics(on,off,config.bg);
    if(result.gloss.maxDiff<=3 || result.gloss.meanDiff<=.014)
      result.warnings.push('Directional SH delta is weak on camera.gloss_key');
    await press('g');const back=await image('gloss-back');sameCamera(q,await shot());
    assert(imageMetrics(on,back,config.bg).meanDiff<.01);
    await press('r');await idle();
    if(highIndex!==initial.index)await press('b');
    check('Directional SH sheen toggle (G) pixel diff and camera invariance');
  }
  const group=k=>/^(hand|shoe)[RL]$/.test(k)?k.slice(0,-1):k;
  const view=async d=>{
    await page.locator('#views button').evaluateAll((buttons,id)=>{
      const button=buttons.find(btn=>btn.dataset.view===id);
      if(!button)throw Error('Missing shot button: '+id);
      button.click();
    },group(d.key));
    if((await shot()).key!==d.key)await click('#side');
    await idle();
  };
  let detailNum=0;
  for(const d of details){
    await view(d);
    camera(await shot(),d,d.yaw??d.yaws[0],d.pitch??0);
    await shape();
    await page.waitForTimeout(180);
    await snap('detail-'+String(++detailNum).padStart(2,'0'));
    if(d.yaws.length>1){
      const state=await shot();
      await press('ArrowRight');const next=await shot();
      assert(d.yaws.some(x=>Math.abs(wrap(x-next.yaw))<1e-5));
      if(d.yaws.some(x=>Math.abs(wrap(x-state.yaw))<1e-5)){
        await click('#prev');sameCamera(state,await shot());
      }
    }
    if(dual){const state=await shot();await press('a');sameCamera(state,await shot());await press('b');sameCamera(state,await shot());}
  }
  check('All '+details.length+' detail shots calibrated and verified');
  const hand=details.find(v=>v.key==='handR')||details.find(v=>group(v.key)==='hand');
  const both=details.find(v=>v.key==='handL')&&details.find(v=>v.key==='handR');
  if(hand){
    await press('1');await press('8');assert.equal((await shot()).key,hand.key);
    if(both){await press('0');assert.equal((await shot()).key,'handL');await click('#side');assert.equal((await shot()).key,'handR');}
    check('Anatomical left/right hand shortcuts');
  }
  const playable=details.filter(v=>group(v.key)==='hand'&&(v.replay_yaws??v.yaws).length>1);
  assert.equal(await page.isVisible('#inspect'),playable.length>0);
  if(playable.length){
    const current=playable.find(v=>v.key===hand.key)||playable[0];
    await view(current);
    const path=current.replay_yaws??current.yaws;
    await press('j');await page.waitForFunction(()=>JSON.parse(document.querySelector('#stage').dataset.shot).mode==='replay');
    const start=await shot();await page.waitForTimeout(600);const mid=await shot();
    assert.equal(mid.key,current.key);
    close(mid.focus,start.focus);close(mid.span,start.span);
    const duration=current.replay_seconds??Math.max(4,(path.length-1)*1.65);
    await page.waitForFunction(()=>JSON.parse(document.querySelector('#stage').dataset.shot).mode==='',null,{timeout:duration*1000+5000});
    camera(await shot(),current,path.at(-1),current.pitch??0);
    await click('#inspect');await page.waitForTimeout(120);await click('#inspect');await idle();
    check('Hand replay sweep completion and interruption');
  }
  await page.emulateMedia({reducedMotion:'no-preference'});await press('4');
  await page.waitForFunction(()=>JSON.parse(document.querySelector('#stage').dataset.shot).mode==='transition');
  await settle();camera(await shot(),{...c,key:'back'},180,c.pitch??0);
  await page.emulateMedia({reducedMotion:'reduce'});await press('r');
  check('Smooth transition and reduced-motion preference');
  let n=1;
  for(const [width,height] of [[1024,650],[390,844],[320,568],[720,365]]){
    await page.setViewportSize({width,height});await page.waitForTimeout(220);
    await press('r');await shape();await page.waitForTimeout(160);
    await snap('0'+(++n)+'-'+width+'x'+height);
    if(details.length){
      await view(hand||details.at(-1));await page.waitForTimeout(180);
      await shape();await snap('0'+n+'-'+width+'x'+height+'-detail');
    }
    await click('#source');assert(await page.isVisible('#original[open]'));await click('#original button');
    if(dual){const prior=await shot();await click('#before');sameCamera(prior,await shot());await click('#after');sameCamera(prior,await shot());}
    check(width+'x'+height+' viewport layout and interactive controls');
  }
  const cdp=await context.newCDPSession(page);
  await cdp.send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:5});
  await page.setViewportSize({width:390,height:844});await press('r');await settle();
  const touch=(type,pts)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:pts.map(([x,y],id)=>({x,y,id:id+1}))});
  await touch('touchStart',[[140,350],[240,350]]);
  for(let t=1;t<=6;t++)await touch('touchMove',[[140-t*5,350+t*4],[240+t*6,350+t*4]]);
  await touch('touchEnd',[]);await page.waitForTimeout(180);
  const pinch=await shot();
  assert(pinch.span<c.span&&Math.abs(pinch.pan[1])>.0001,'Two-finger pinch zoom and pan did not take effect');
  check('Touch pinch-zoom and pan emulation');
  assert.deepEqual(result.requests,[],'Unexpected external network requests');
  assert.deepEqual(result.errors,[],'Console or page errors detected');
  check('Strict offline execution with zero errors');
  result.ok=true;
}catch(exc){
  result.failure=String(exc.stack||exc).slice(0,3000);
  console.error(result.errors,result.failure);process.exitCode=1;
}finally{
  fs.writeFileSync(join(output,'verify.json'),JSON.stringify(result,null,2)+'\n',{flag:'wx'});
  if(browser)await browser.close();
}
