#!/usr/bin/env node
// Usage: node viewer/verify-overview.mjs delivery/index.html out_dir [--build site.json]
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {join, resolve, dirname, basename} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {createHash} from 'node:crypto';
import {launch} from './review-utils.mjs';

const {values,positionals}=parseArgs({options:{build:{type:'string'}},allowPositionals:true});
if(positionals.length!==2)throw Error('Usage: node viewer/verify-overview.mjs delivery/index.html out_dir [--build site.json]');
const file=resolve(positionals[0]),url=pathToFileURL(file), output=resolve(positionals[1]);
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
const manifest=values.build?read(resolve(values.build)):null;
const digest=async p=>{const h=createHash('sha256');for await(const b of fs.createReadStream(p))h.update(b);return h.digest('hex');};
const sha256=await digest(file);
if(manifest){
  assert.equal(sha256,manifest.output.sha256,'Overview HTML hash disagrees with build manifest');
  for(const [name,item] of Object.entries(manifest.files)){
    assert.equal(await digest(join(dirname(file),name)),item.sha256,name+' changed since overview build');
  }
}
assert(!fs.existsSync(output),'Choose a fresh verification output directory');
fs.mkdirSync(output,{recursive:true});
const result={file:basename(file),sha256,tool:'Chromium headless shell',offline:true,ok:false,checks:[],errors:[],requests:[],warnings:[],chapters:[]};
const check=s=>{result.checks.push(s);console.log('OK:',s);};
let browser;
try{
  browser=await launch();
  result.browser=browser.version();
  const context=await browser.newContext({offline:true,serviceWorkers:'block',acceptDownloads:true,locale:'en-US',viewport:{width:1440,height:900},deviceScaleFactor:1,reducedMotion:'reduce'});
  context.on('request',req=>{
    const uri=new URL(req.url());
    if(uri.protocol==='file:'&&fileURLToPath(uri).startsWith(dirname(file)+'/'))return;
    if(!['blob:','data:'].includes(uri.protocol))result.requests.push(req.url().slice(0,160));
  });
  context.on('page',p=>{
    p.on('console',msg=>{
      if(msg.type()==='error')result.errors.push(msg.text().slice(0,300));
      if(msg.type()==='warning')result.warnings.push(msg.text().slice(0,300));
    });
    p.on('pageerror',err=>result.errors.push(String(err).slice(0,300)));
  });
  const page=await context.newPage();
  page.setDefaultTimeout(10000);
  const click=s=>page.locator(s).click();
  const snap=async(label,full=false)=>page.screenshot({path:join(output,label+'.jpg'),type:'jpeg',quality:91,fullPage:full});
  await page.goto(url.href,{waitUntil:'load',timeout:60000});
  await page.waitForFunction(()=>document.body.dataset.ready==='true');
  const meta=await page.locator('#metadata').evaluate(el=>JSON.parse(el.textContent));
  if(manifest)assert.deepEqual(meta,manifest.meta);
  const links=await page.locator('a[href]').evaluateAll(elements=>elements.map(a=>a.href));
  for(const href of links){
    const src=new URL(href);
    assert.equal(src.protocol,'file:','External link detected in offline overview');
    const path=fileURLToPath(src);
    assert(path.startsWith(dirname(file)+'/')&&fs.existsSync(path),'Broken local link: '+basename(path));
  }
  const names=meta.chapters,cards=page.locator('#list button');
  assert.equal(await cards.count(),names.length);
  assert.equal(await page.locator('#notes').evaluate(a=>decodeURIComponent(a.pathname.split('/').pop())),decodeURIComponent(meta.notes||'review-notes.md'));
  assert.equal(await page.locator('#download').getAttribute('download'),'model.ply');
  for(const id of ['#open','#go3d'])assert.equal(await page.locator(id).getAttribute('href'),meta.viewer);
  assert.equal(await digest(join(dirname(file),'model.ply')),meta.models[1].sha256);
  check('Local assets, review notes, and Model B PLY hash');
  const video=async id=>page.locator(id).evaluate(v=>({w:v.videoWidth,h:v.videoHeight,d:v.duration,t:v.currentTime,state:v.readyState,paused:v.paused,speed:v.playbackRate,error:v.error?.message}));
  for(const [id,ref] of [['#orbit',meta.orbit],['#film',meta.compare]]){
    await page.waitForFunction(s=>document.querySelector(s).readyState>=1||document.querySelector(s).error,id);
    const v=await video(id);
    assert(!v.error,JSON.stringify(v));assert.equal(v.w,ref.width);assert.equal(v.h,ref.height);
    assert(Math.abs(v.d-ref.duration)<.12,'Video duration mismatch');
  }
  const layout=async()=>{
    const problems=await page.evaluate(()=>{
      const out=[];
      if(document.documentElement.scrollWidth>innerWidth+.5)out.push('horizontal overflow');
      for(const selector of ['.mast','.heading','.ctas','.stats','.sectionHead','.tabs','.caption','.pairControl','.under','.transport','.files','.archiveGrid','.foot']){
        for(const node of document.querySelectorAll(selector)){
          const visible=[...node.children].filter(e=>e.getClientRects().length);
          for(const [i,el] of visible.entries()){
            const b=el.getBoundingClientRect();
            if(b.x<-.5||b.right>innerWidth+.5)out.push(selector+' overflow '+(el.id||el.nodeName));
            for(const other of visible.slice(i+1)){
              const r=other.getBoundingClientRect();
              if(Math.min(b.right,r.right)-Math.max(b.x,r.x)>1&&Math.min(b.bottom,r.bottom)-Math.max(b.y,r.y)>1)out.push(selector+' overlap');
            }
          }
        }
      }
      const el=document.querySelector('#list [aria-pressed=true]');
      const r=el.getBoundingClientRect(),b=el.parentElement.getBoundingClientRect();
      if(r.x<b.x-1||r.right>b.right+1||r.top<b.top-1||r.bottom>b.bottom+1)out.push('selected chapter out of view');
      return out;
    });
    assert.deepEqual(problems,[],JSON.stringify(page.viewportSize())+' '+problems.join(', '));
  };
  await layout();await snap('01-cover');await snap('02-full',true);
  await click('#orbitPanel .toggle');await page.waitForFunction(()=>document.querySelector('#orbit').currentTime>.16);
  await click('#orbit');assert((await video('#orbit')).paused);
  const seek=async(selector,percent)=>{
    const bar=page.locator(selector);
    await bar.scrollIntoViewIfNeeded();
    const rect=await bar.boundingBox();
    await page.mouse.click(rect.x+rect.width*percent,rect.y+rect.height/2);
  };
  await seek('#orbitPanel input',.63);
  let v=await video('#orbit');assert(Math.abs(v.t/v.d-.63)<.08,'Orbit seek position mismatch');
  if(await page.isVisible('#orbitPanel .expand')){
    await click('#orbitPanel .expand');await page.waitForFunction(()=>document.fullscreenElement?.id==='orbitPanel');
    await click('#orbitPanel .expand');await page.waitForFunction(()=>!document.fullscreenElement);
  }
  check('Both videos decode cleanly; orbit playback, seek, and fullscreen work');
  await click('.secondary');await layout();await snap('03-pair');
  const select=async i=>{
    await cards.nth(i).click();
    await page.waitForFunction(n=>document.querySelector('#compare').dataset.selected===String(n),i);
    assert.equal(await page.locator('#part').textContent(),names[i].label);
    assert.equal(await page.locator('#detail').getAttribute('href'),names[i].href);
  };
  const split=async fraction=>{
    const input=page.locator('#split');
    await input.scrollIntoViewIfNeeded();
    const r=await input.boundingBox(),current=Number(await input.inputValue())/100;
    await page.mouse.move(r.x+r.width*current,r.y+r.height*.5);
    await page.mouse.down();
    await page.mouse.move(r.x+r.width*fraction,r.y+r.height*.5,{steps:6});
    await page.mouse.up();
    const v=Number(await input.inputValue());
    assert(Math.abs(v-fraction*100)<=2,'Slider did not reach target position: '+v);
    assert(Math.abs((await page.locator('#pair').evaluate(el=>parseFloat(el.style.getPropertyValue('--split'))))-v)<.1);
    const cutoff=await page.locator('#a').evaluate(el=>getComputedStyle(el).clipPath);
    assert(cutoff.includes((100-v)+'%'),'Image clip-path did not update: '+cutoff);
    return v;
  };
  for(let i=0;i<names.length;i++){
    await select(i);
    const frames=await page.locator('#pair img').evaluateAll(async images=>{
      await Promise.all(images.map(img=>img.decode()));
      return images.map(img=>[img.id,img.getAttribute('src'),img.naturalWidth,img.naturalHeight]);
    });
    const px=names[i].size;
    assert.deepEqual(frames,[['b',names[i].B,px,px],['a',names[i].A,px,px]]);
    const value=await split(i%2?.68:.32);
    await layout();
    result.chapters.push({key:names[i].key,label:names[i].label,frames,slider:value});
    await page.locator('#pair').screenshot({path:join(output,'pair-'+String(i+1).padStart(2,'0')+'.jpg'),quality:93});
  }
  await click('#onlyA');assert.equal(await page.inputValue('#split'),'100');
  await click('#onlyB');assert.equal(await page.inputValue('#split'),'0');
  await click('#equal');assert.equal(await page.inputValue('#split'),'50');
  await page.locator('#split').focus();await page.keyboard.press('ArrowRight');assert.equal(await page.inputValue('#split'),'51');
  check(names.length+' A/B chapter pairs, split slider, presets, and keyboard stepping');
  await select(0);
  await click('#filmBtn');await page.waitForFunction(()=>!document.querySelector('#film').paused);
  await page.locator('#compare').evaluate(el=>el.scrollIntoView());
  await page.waitForTimeout(250);await layout();await snap('04-compare');
  await click('.speed');assert.equal((await video('#film')).speed,.5);
  for(let i=0;i<names.length;i++){
    await select(i);
    await page.waitForFunction(t=>{
      const v=document.querySelector('#film');
      return !v.seeking&&v.readyState>=2&&v.currentTime>=t-.05&&v.currentTime<t+.8;
    },names[i].t);
    const sample=await video('#film');
    result.chapters[i].seek={expected:names[i].t,actual:sample.t};
    assert(!sample.paused,'Comparison video did not resume after chapter click');
  }
  await click('#filmPanel .toggle');assert((await video('#film')).paused);
  await seek('#filmPanel input',.2);
  await page.waitForFunction(()=>!document.querySelector('#film').seeking);
  const stamp=(await video('#film')).t;
  const playing=Math.max(0,names.findLastIndex(x=>x.t<=stamp+.0001));
  await page.waitForFunction(k=>document.querySelector('#compare').dataset.selected===String(k),playing);
  await click('#stillBtn');
  assert((await video('#film')).paused);
  assert.equal(await page.locator('#part').textContent(),names[playing].label);
  check('Reel playback, 0.5x speed, chapter seek sync, and return to split slider');
  const specific=names.findIndex(x=>x.href.includes('#'));
  if(specific>=0)await select(specific);
  const [popup]=await Promise.all([context.waitForEvent('page'),click('#detail')]);
  await popup.waitForFunction(()=>document.body.dataset.ready||document.body.dataset.error,null,{timeout:90000});
  const actual=await popup.locator('#stage').evaluate(el=>JSON.parse(el.dataset.shot));
  assert.equal(actual.index,1);
  if(specific>=0){
    const expected=names[specific];
    assert.equal(actual.key,expected.target);
    assert(Math.abs(actual.pitch-expected.pitch)<1e-5,'Viewer pitch mismatch');
    assert(Math.abs(((actual.yaw-expected.yaw+180)%360+360)%360-180)<1e-5,'Viewer yaw mismatch');
  }
  await popup.close();
  check('Deep-link from overview opens 3D viewer on Model B at exact chapter camera');
  await page.bringToFront();
  const [download]=await Promise.all([page.waitForEvent('download'),click('#download')]);
  assert.equal(download.suggestedFilename(),'model.ply');
  assert.equal(await digest(await download.path()),meta.models[1].sha256);
  await download.delete();
  check('PLY download matches Model B SHA-256 byte-for-byte');
  let j=4;
  for(const [width,height] of [[1024,650],[390,844],[320,568],[720,365]]){
    await page.setViewportSize({width,height});
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.waitForTimeout(140);await layout();
    await snap('0'+(++j)+'-'+width+'x'+height,true);
    await select(names.length-1);await split(.42);await layout();
    await click('#filmBtn');await select(0);await layout();await click('#stillBtn');
    check(width+'x'+height+' responsive viewport check');
  }
  assert.deepEqual(result.requests,[],'Unexpected external network requests');
  assert.deepEqual(result.errors,[],'Console or page errors detected');
  check('Strict offline overview audit passed with zero errors');
  result.ok=true;
}catch(exc){
  result.failure=String(exc.stack||exc).slice(0,3000);
  console.error(result.errors,result.failure);process.exitCode=1;
}finally{
  fs.writeFileSync(join(output,'verify.json'),JSON.stringify(result,null,2)+'\n',{flag:'wx'});
  if(browser)await browser.close();
}
