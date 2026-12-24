import {Viewer, RenderMode, SceneRevealMode, KSplatLoader} from '@mkkellogg/gaussian-splats-3d';
import {Vector3} from 'three';

const $=id=>document.getElementById(id);
const cfg=JSON.parse($('config').textContent), spec=cfg.camera;
const DEG=180 / Math.PI, clamp=(x,min,max)=>Math.min(max,Math.max(min,x));
const wrap=a=>((a+180)%360+360)%360-180;
const nearest=(list,value,delta=(a,b)=>Math.abs(a-b))=>
  list.reduce((i,x,j)=>delta(x,value)<delta(list[i],value) ? j : i,0);
const pressed=(node,flag)=>node.setAttribute('aria-pressed',String(flag));
const say=(node,s)=>{if(node.textContent!==s)node.textContent=s;};
document.documentElement.style.setProperty('--bg',cfg.bg);
function error(message){
  $('status').hidden=false;
  $('message').textContent=message;
  document.body.dataset.error=message;
}
function bytes(node){
  const raw=node.textContent;
  node.remove();
  if(Uint8Array.fromBase64)return Uint8Array.fromBase64(raw);
  const data=new Uint8Array(raw.length*.75-(raw.endsWith('==')?2:raw.endsWith('=')?1:0));
  for(let i=0,j=0;i<raw.length;i+=65536){
    const chunk=atob(raw.slice(i,i+65536));
    for(let k=0;k<chunk.length;k++) data[j++]=chunk.charCodeAt(k);
  }
  return data;
}
async function unpack(node){
  const u=bytes(node);
  if(cfg.encoding!=='gzip')return u.buffer;
  if(typeof DecompressionStream==='undefined')throw Error('Use a modern browser supporting DecompressionStream for offline unpacking.');
  const raw=new Blob([u]).stream().pipeThrough(new DecompressionStream('gzip'));
  return await new Response(raw).arrayBuffer();
}
async function main(){
  const root=$('stage'), radius=spec.radius;
  const pivot=new Vector3(...spec.pivot), up=new Vector3(0,1,0);
  function eye(yaw,pitch){
    const az=(spec.front_yaw+yaw)/DEG, el=pitch/DEG;
    return new Vector3(Math.sin(az)*Math.cos(el),Math.sin(el),Math.cos(az)*Math.cos(el))
              .multiplyScalar(radius).add(pivot);
  }
  const viewer=new Viewer({
    rootElement:root, initialCameraPosition:eye(0,spec.pitch).toArray(), initialCameraLookAt:pivot.toArray(),
    cameraUp:up.toArray(), renderMode:RenderMode.OnChange, sceneRevealMode:SceneRevealMode.Instant,
    enableOptionalEffects:true,gpuAcceleratedSort:false,sharedMemoryForWorkers:false,
    integerBasedSort:false,sphericalHarmonicsDegree:cfg.sh,ignoreDevicePixelRatio:window.devicePixelRatio>2.5
  });
  viewer.removeEventHandlers();
  viewer.renderer.setClearColor(cfg.bg,1);
  const {camera,controls}=viewer;
  controls.minDistance=controls.maxDistance=radius;
  controls.enableZoom=controls.enablePan=false;
  controls.minPolarAngle=.0001;
  controls.maxPolarAngle=Math.PI-.0001;
  controls.dampingFactor=.15;
  controls.rotateSpeed=.6;
  camera.near=radius*.005;
  camera.far=radius*4;
  camera.updateProjectionMatrix();
  viewer.renderer.domElement.addEventListener('webglcontextlost',()=>error('WebGL context lost. Reload the page to retry.'));
  const models=[];
  for(const node of [$('model'),$('second')].filter(Boolean)){
    const buffer=await KSplatLoader.loadFromFileData(await unpack(node));
    if(buffer.getSplatCount()!==cfg.models[models.length].packed_count)throw Error('Packed splat count disagrees with build manifest.');
    models.push(buffer);
  }
  await viewer.addSplatBuffers(models,models.map(()=>({splatAlphaRemovalThreshold:1})),true,false,false,false,false);

  const front={...spec,key:'front',yaw:0,yaws:spec.yaws??[0,90,180,-90],
    label:({full:'Full',half:'Half',head:'Head',bust:'Bust'})[cfg.scope]||'Front'};
  const back={...front,key:'back',yaw:180,label:'Back'};
  const views=[front,back,...spec.details], lookup=new Map(views.map(v=>[v.key,v]));
  const shortcuts={front:'1',half:'2',face:'3',back:'4',profile:'7',hand:'8',shoe:'9',hair:'H',outfit:'C'};
  const labels={half:'Half',face:'Face',profile:'Profile',hand:'Hands',shoe:'Shoes',hair:'Hair',outfit:'Outfit',handR:'Right Hand',handL:'Left Hand',shoeR:'Right Foot',shoeL:'Left Foot'};
  const paired={handR:'handL',handL:'handR',shoeR:'shoeL',shoeL:'shoeR'};
  const group=key=>Object.hasOwn(paired,key)?key.slice(0,-1):key;
  const groups=new Map();
  for(const v of views){
    const id=group(v.key);
    if(!groups.has(id))groups.set(id,[]);
    groups.get(id).push(v);
  }
  for(const id of ['hand','shoe']){
    const list=groups.get(id);
    if(list?.[0].key.endsWith('L'))list.reverse();
  }
  const handPath=v=>v.replay_yaws??v.yaws;
  const hands=(groups.get('hand')||[]).filter(v=>handPath(v).length>1);
  const sourceAspect=cfg.source.size[0]/cfg.source.size[1];
  const name=v=>v.label||(Object.hasOwn(labels,v.key)?labels[v.key]:v.key);
  const aspect=v=>v.aspect??(v===front||v===back?sourceAspect:1);
  const crop={span:spec.span,panX:0,panY:0,focus:new Vector3(...spec.center),aspect:aspect(front)};
  let active=front, index=models.length-1, frame=0, mode='', points=false;
  const orbit=$('orbit'), inspect=$('inspect');
  const held=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
  function orient(){
    const b=camera.position.clone().sub(pivot).normalize();
    return {yaw:wrap(Math.atan2(b.x,b.z)*DEG-spec.front_yaw),pitch:Math.asin(clamp(b.y,-1,1))*DEG};
  }
  function effective(){
    return crop.span*Math.max(1,crop.aspect*root.clientHeight/Math.max(1,root.clientWidth));
  }
  const yawIndex=yaw=>nearest(active.yaws,yaw,(a,b)=>Math.abs(wrap(a-b)));
  const fmt=v=>Number(v.toFixed(1))+'°';
  function fit(){
    const w=Math.max(1,root.clientWidth), h=Math.max(1,root.clientHeight);
    const H=effective();
    const b=camera.position.clone().sub(pivot).normalize();
    const right=up.clone().cross(b).normalize();
    const camUp=b.clone().cross(right);
    // Match offline gsplat camera optical axis by subtracting pivot offset before view-window shift.
    const relative=crop.focus.clone().sub(pivot);
    const div=1-relative.dot(b)/radius;
    const x=crop.panX+relative.dot(right)/div;
    const y=crop.panY+relative.dot(camUp)/div;
    camera.fov=2*DEG*Math.atan(H/(2*radius));
    camera.setViewOffset(w,h,x*h/H,-y*h/H,w,h);
    viewer.forceRenderNextFrame();
    const {yaw,pitch}=orient();
    say($('yaw'),'Yaw '+fmt(Math.abs(yaw)>179.95?180:yaw));
    say($('pitch'),'Pitch '+fmt(pitch));
    const j=yawIndex(yaw);
    say($('cursor'),(Math.abs(wrap(active.yaws[j]-yaw))<.05?(j+1):'-')+' / '+active.yaws.length);
    root.dataset.shot=JSON.stringify({
      key:active.key,index,mode,points,yaw,pitch,radius:camera.position.distanceTo(pivot),
      position:camera.position.toArray(),target:controls.target.toArray(),
      direction:camera.getWorldDirection(new Vector3()).toArray(),fov:camera.fov,focus:crop.focus.toArray(),
      span:crop.span,aspect:crop.aspect,pan:[crop.panX,crop.panY],effectiveHeight:H,windowOffset:[x,y],projected:crop.focus.clone().project(camera).toArray(),
      visible:models.map((_,n)=>viewer.splatMesh.getScene(n).visible)
    });
  }
  function angle(yaw,pitch){
    controls.target.copy(pivot);
    camera.position.copy(eye(yaw,pitch));
    camera.up.copy(up);
    camera.lookAt(pivot);
    controls.update();
    fit();
  }
  controls.addEventListener('change',fit);
  new ResizeObserver(()=>{
    fit();
    $('views').querySelector('[aria-pressed=true]')?.scrollIntoView({behavior:'instant',block:'nearest',inline:'nearest'});
  }).observe(root);
  function stop(freeze=true){
    cancelAnimationFrame(frame);
    frame=0;mode='';
    pressed(orbit,false);pressed(inspect,false);
    say(orbit.querySelector('span'),'Auto Orbit');
    say(inspect.querySelector('span'),'Hand Sweep');
    if(freeze){
      const position=camera.position.clone();
      controls.enableDamping=false;
      controls.update();
      camera.position.copy(position);controls.update();
      controls.enableDamping=true;
    }
    fit();
  }
  function activate(v){
    active=v;
    say($('focusName'),name(v));
    $('focusName').title=name(v);
    $('side').hidden=!lookup.has(paired[v.key]);
    say($('side').querySelector('span'),'Swap');
    $('step').hidden=v.yaws.length<2;
    for(const btn of $('views').children){
      const on=btn.dataset.view===group(v.key);
      pressed(btn,on);
      if(on)btn.scrollIntoView({behavior:'instant',block:'nearest',inline:'nearest'});
    }
  }
  function transition(v,yaw=v.yaw,pitch=v.pitch,keep=false,instant=false){
    stop();
    const a=orient(), delta=wrap(yaw-a.yaw);
    const from={...crop,focus:crop.focus.clone()};
    const to=keep?from:{span:v.span,panX:0,panY:0,focus:new Vector3(...v.center),aspect:aspect(v)};
    const duration=held()||instant?0:370+Math.abs(delta)*1.7;
    activate(v);
    const t0=performance.now();
    function step(now){
      const t=duration===0?1:clamp((now-t0)/duration,0,1);
      const k=t*t*(3-2*t);
      for(const prop of ['span','panX','panY','aspect'])crop[prop]=from[prop]+(to[prop]-from[prop])*k;
      crop.focus.lerpVectors(from.focus,to.focus,k);
      mode=t<1?'transition':'';
      angle(a.yaw+delta*k,a.pitch+(pitch-a.pitch)*k);
      frame=t<1?requestAnimationFrame(step):0;
    }
    step(t0);
  }
  const select=id=>{
    const next=lookup.get(paired[active.key]);
    transition(group(active.key)===id&&next?next:groups.get(id)[0]);
  };
  function seek(dir){
    const {yaw,pitch}=orient(), n=active.yaws.length;
    if(n>1)transition(active,active.yaws[(yawIndex(yaw)+dir+n)%n],pitch,true);
  }
  function tilt(value){
    transition(active,orient().yaw,value,true);
  }
  let glossy=true;
  function light(){
    const n=glossy?Math.min(cfg.models[index].degree,cfg.sh):0;
    if(cfg.sh>0)viewer.setActiveSphericalHarmonicsDegrees(n);
    $('gloss').hidden=cfg.models[index].degree===0||cfg.sh===0;
    say($('gloss').querySelector('span'),n?'SH Sheen':'Flat SH0');
    pressed($('gloss'),n>0);
    document.body.dataset.sh=String(n);
    fit();
  }
  function setModel(n){
    stop();index=n;
    models.forEach((_,i)=>viewer.splatMesh.getScene(i).visible=i===index);
    pressed($('before'),index===0);pressed($('after'),index===1);
    light();say($('detail'),'3DGS · '+models[n].getSplatCount().toLocaleString('en-US')+' splats');
    fit();
  }
  function autoplay(){
    const running=mode==='orbit';
    stop();
    if(running)return;
    mode='orbit';
    pressed(orbit,true);say(orbit.querySelector('span'),'Pause Orbit');
    const a=orient(), t0=performance.now();
    function tick(now){
      angle(a.yaw+360*(now-t0)/26000,a.pitch);
      frame=requestAnimationFrame(tick);
    }
    tick(t0);
  }
  function replay(){
    const running=mode==='replay';
    stop();
    if(running||!hands.length)return;
    const item=hands.includes(active)?active:hands[0], path=handPath(item);
    activate(item);
    Object.assign(crop,{span:item.span,panX:0,panY:0,aspect:aspect(item)});
    crop.focus.fromArray(item.center);
    pressed(inspect,true);say(inspect.querySelector('span'),'Stop Sweep');
    mode='replay';
    const duration=(item.replay_seconds??Math.max(4,(path.length-1)*1.65))*1000;
    const t0=performance.now();
    function tick(now){
      const k=clamp((now-t0)/duration,0,1)*(path.length-1);
      const j=Math.min(path.length-2,Math.floor(k));
      const w=.5-.5*Math.cos(Math.PI*(k-j));
      angle(path[j]+wrap(path[j+1]-path[j])*w,item.pitch);
      if(k>=path.length-1){stop();return;}
      frame=requestAnimationFrame(tick);
    }
    tick(t0);
  }
  const actions=new Map();
  function key(k,f){actions.set(k.toUpperCase(),f);}
  function help(k,text){
    const t=document.createElement('dt'), d=document.createElement('dd');
    t.textContent=k;d.textContent=text;$('keys').append(t,d);
  }
  if(cfg.sh>0){
    $('gloss').onclick=()=>{if($('gloss').hidden)return;glossy=!glossy;light();};
    key('G',$('gloss').onclick);help('G','Toggle directional SH sheen on/off');
  }
  const shotKeys=[];
  for(const [id,list] of groups){
    const title=list.length>1?labels[id]||name(list[0]):name(list[0]);
    const btn=document.createElement('button'), txt=document.createElement('span');
    btn.dataset.view=id;btn.type='button';txt.textContent=title;
    btn.append(txt);btn.onclick=()=>select(id);
    const shortcut=Object.hasOwn(shortcuts,id)?shortcuts[id]:undefined;
    if(shortcut){
      const kbd=document.createElement('kbd');
      kbd.textContent=shortcut;btn.append(kbd);
      key(shortcut,btn.onclick);shotKeys.push(shortcut+' '+title);
    }
    btn.title=title+(list.length>1?' (press again to swap side)':'')+(shortcut?' ('+shortcut+')':'');
    $('views').append(btn);
  }
  help('Shots',shotKeys.join('  '));
  $('side').onclick=()=>{const other=lookup.get(paired[active.key]);if(other)transition(other);};
  if(views.some(v=>lookup.has(paired[v.key]))){key('0',$('side').onclick);help('0','Swap left/right hand or foot');}
  $('next').onclick=()=>seek(1);$('prev').onclick=()=>seek(-1);
  key('ArrowRight',$('next').onclick);key('ArrowLeft',$('prev').onclick);
  help('Left / Right','Step through calibrated angles for current shot');
  $('tilt').hidden=spec.pitches.length<2;
  if(!$('tilt').hidden){
    $('tilt').onclick=()=>tilt(spec.pitches[(nearest(spec.pitches,orient().pitch)+1)%spec.pitches.length]);
    key('T',$('tilt').onclick);help('T','Cycle pitch elevations ('+spec.pitches.map(fmt).join(', ')+')');
  }
  if(Math.max(...spec.pitches)>spec.pitch){key('5',()=>tilt(Math.max(...spec.pitches)));help('5','High pitch');}
  if(Math.min(...spec.pitches)<spec.pitch){key('6',()=>tilt(Math.min(...spec.pitches)));help('6','Low pitch');}
  if(models.length===2){
    $('switch').hidden=false;
    [$('before'),$('after')].forEach((btn,n)=>{
      say(btn.querySelector('span'),cfg.labels[n]);
      btn.title=cfg.labels[n]+' (same camera)';
      btn.setAttribute('aria-label',(n?'B ':'A ')+cfg.labels[n]);
      btn.onclick=()=>setModel(n);key(n?'B':'A',btn.onclick);
    });
    help('A / B','Toggle '+cfg.labels.join(' / ')+' at exact same camera');
  }
  inspect.hidden=hands.length===0;
  if(hands.length){
    inspect.onclick=replay;key('J',replay);help('J','Play or stop hand close-up sweep');
  }
  orbit.onclick=autoplay;
  key(' ',autoplay);help('Space','Toggle auto-orbit');
  $('reset').onclick=()=>transition(front);
  key('R',$('reset').onclick);help('R','Reset to front view');
  $('points').onclick=()=>{
    points=!points;
    viewer.splatMesh.setPointCloudModeEnabled(points);
    viewer.splatMesh.setSplatScale(points?2.3:1);
    pressed($('points'),points);fit();
  };
  key('P',$('points').onclick);help('P','Toggle point-cloud visualization');
  if(document.fullscreenEnabled){
    $('full').onclick=async()=>{
      if(document.fullscreenElement)await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    };
    document.addEventListener('fullscreenchange',()=>{
      $('full').title=document.fullscreenElement?'Exit fullscreen (F)':'Fullscreen (F)';
      $('full').setAttribute('aria-label',$('full').title);
      pressed($('full'),!!document.fullscreenElement);fit();
    });
    key('F',$('full').onclick);help('F','Toggle fullscreen');
  }else $('full').hidden=true;
  for(const [trigger,id,k] of [['source','original','I'],['hint','help','?']]){
    const dlg=$(id);
    $(trigger).onclick=()=>{stop();dlg.showModal();};
    dlg.querySelector('button').onclick=()=>dlg.close();
    dlg.addEventListener('click',e=>{if(e.target===dlg)dlg.close();});
    key(k,$(trigger).onclick);
  }
  help('I / ?','Show source photo or help (Esc to close)');
  document.addEventListener('keydown',e=>{
    if(e.metaKey||e.ctrlKey||e.altKey||e.repeat||document.querySelector('dialog[open]'))return;
    const action=actions.get(e.key.toUpperCase());
    if(action){e.preventDefault();action();}
  });

  let pan=null,pinch=null;
  const touches=new Map();
  function two(){
    const [a,b]=[...touches.values()];
    return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,span:Math.max(3,Math.hypot(a.x-b.x,a.y-b.y))};
  }
  const minSpan=Math.min(...views.map(v=>v.span))/6;
  const maxSpan=Math.max(...views.map(v=>v.span))*2;
  function shift(dx,dy,scale=1){
    const px=effective()/Math.max(1,root.clientHeight);
    crop.span=clamp(crop.span*scale,minSpan,maxSpan);
    crop.panX=clamp(crop.panX-dx*px,-maxSpan,maxSpan);
    crop.panY=clamp(crop.panY+dy*px,-maxSpan,maxSpan);
    fit();
  }
  root.addEventListener('wheel',e=>{
    e.preventDefault();stop();
    const f=e.deltaMode===1?16:e.deltaMode===2?root.clientHeight:1;
    shift(0,0,Math.exp(clamp(e.deltaY*f*.00135,-.7,.7)));
  },{passive:false,capture:true});
  root.addEventListener('contextmenu',e=>e.preventDefault());
  root.addEventListener('pointerdown',e=>{
    stop();
    if(e.pointerType==='touch'){
      touches.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(touches.size===2)pinch=two();
    }else if(e.button===2){
      root.setPointerCapture(e.pointerId);
      pan={id:e.pointerId,x:e.clientX,y:e.clientY};
      e.stopPropagation();e.preventDefault();
    }
  },true);
  root.addEventListener('pointermove',e=>{
    if(e.pointerType==='touch'&&touches.has(e.pointerId)){
      touches.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(touches.size===2&&pinch){
        const now=two();shift(now.x-pinch.x,now.y-pinch.y,pinch.span/now.span);pinch=now;
      }
    }else if(pan&&pan.id===e.pointerId){
      shift(e.clientX-pan.x,e.clientY-pan.y);
      pan.x=e.clientX;pan.y=e.clientY;
    }
  },true);
  function release(e){
    if(e.pointerType==='touch'){touches.delete(e.pointerId);pinch=null;}
    if(pan&&pan.id===e.pointerId)pan=null;
  }
  for(const event of ['pointerup','pointercancel','lostpointercapture'])root.addEventListener(event,release,true);
  const [viewKey,lens]=location.hash.slice(1).split('?');
  let hash='';try{hash=decodeURIComponent(viewKey);}catch{}
  const requested=lookup.get(hash)||groups.get(hash)?.[0]||front;
  const query=new URLSearchParams(lens);
  const heading=Number(query.get('yaw')), tiltAngle=Number(query.get('pitch'));
  const chapter=lookup.has(hash)&&query.has('yaw')&&query.has('pitch')&&
    Number.isFinite(heading)&&Math.abs(tiltAngle)<90;
  transition(requested,chapter?heading:requested.yaw,chapter?tiltAngle:requested.pitch,false,true);
  setModel(index);
  viewer.start();
  $('status').hidden=true;
  document.body.dataset.ready='true';
}
const timer=setTimeout(()=>{
  if(!document.body.dataset.ready)say($('message'),'Taking longer than expected. Check WebGL 2 and WebAssembly support.');
},30000);
main().catch(exc=>{
  console.error(exc);error('Failed to load model. Check WebGL 2 and WebAssembly support.');
}).finally(()=>clearTimeout(timer));
