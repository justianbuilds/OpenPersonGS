'use strict';
const $=id=>document.getElementById(id);
const meta=JSON.parse($('metadata').textContent), chapters=meta.chapters;
const orbit=$('orbit'), film=$('film'), split=$('split');
let current=0, playingFilm=false;
const pad=n=>String(n).padStart(2,'0');
const time=n=>pad(Math.floor(n/60))+':'+pad(Math.floor(n%60));
const pressed=(el,yes)=>el.setAttribute('aria-pressed',String(yes));
const play=video=>video.play().catch(err=>{
  if(!['AbortError','NotAllowedError'].includes(err.name))video.closest('.player').querySelector('.fallback').hidden=false;
});
function player(video,other,name){
  const panel=video.closest('.player'),toggle=panel.querySelector('.toggle');
  const expand=panel.querySelector('.expand'),bar=panel.querySelector('input');
  const speed=panel.querySelector('.speed'),label=panel.querySelector('time');
  function status(){
    toggle.setAttribute('aria-label',(video.paused?'Play ':'Pause ')+name);
    toggle.querySelector('use').setAttribute('href',video.paused?'#play':'#pause');
  }
  function sync(){
    if(!Number.isFinite(video.duration))return;
    const fraction=video.currentTime/video.duration;
    bar.value=Math.round(1000*fraction);
    bar.style.setProperty('--progress',fraction*100+'%');
    label.textContent=time(video.currentTime);
    bar.setAttribute('aria-valuetext',time(video.currentTime));
    if(video===film&&playingFilm&&!video.seeking){
      let i=0;
      while(i+1<chapters.length&&chapters[i+1].t<=video.currentTime+.0001)i++;
      if(i!==current)select(i,false);
    }
  }
  toggle.onclick=video.onclick=()=>video.paused?play(video):video.pause();
  video.addEventListener('play',()=>{other.pause();status();});
  video.addEventListener('pause',status);
  video.addEventListener('ended',status);
  for(const evt of ['timeupdate','loadedmetadata','seeked'])video.addEventListener(evt,sync);
  const failure=()=>{panel.querySelector('.fallback').hidden=false;};
  video.addEventListener('error',failure);
  if(video.error)failure();
  bar.oninput=()=>{
    if(Number.isFinite(video.duration))video.currentTime=video.duration*(bar.valueAsNumber/1000);
    sync();
  };
  if(speed)speed.onclick=()=>{
    video.playbackRate=video.playbackRate===1?.5:video.playbackRate===.5?2:1;
    speed.textContent=video.playbackRate+'x';
  };
  if(document.fullscreenEnabled&&panel.requestFullscreen){
    expand.onclick=()=>document.fullscreenElement?document.exitFullscreen():panel.requestFullscreen();
    document.addEventListener('fullscreenchange',()=>{
      expand.setAttribute('aria-label',document.fullscreenElement===panel?'Exit fullscreen':'Fullscreen '+name);
    });
  }else if(video.webkitEnterFullscreen){
    expand.onclick=()=>video.webkitEnterFullscreen();
  }else expand.hidden=true;
  sync();
}
function ratio(x){
  split.value=x;
  $('pair').style.setProperty('--split',x+'%');
  $('ratio').textContent=x+' / '+(100-x);
  split.setAttribute('aria-valuetext','A '+x+'%, B '+(100-x)+'%');
  pressed($('onlyA'),x===100);pressed($('onlyB'),x===0);pressed($('equal'),x===50);
}
split.oninput=()=>ratio(split.valueAsNumber);
$('equal').onclick=()=>ratio(50);
$('onlyA').onclick=()=>ratio(100);
$('onlyB').onclick=()=>ratio(0);
$('pair').ondblclick=()=>ratio(50);
function reveal(button){
  const holder=$('list'), el=button.getBoundingClientRect(), box=holder.getBoundingClientRect();
  if(el.left<box.left)holder.scrollLeft+=el.left-box.left;
  else if(el.right>box.right)holder.scrollLeft+=el.right-box.right;
  if(el.top<box.top)holder.scrollTop+=el.top-box.top;
  else if(el.bottom>box.bottom)holder.scrollTop+=el.bottom-box.bottom;
}
function select(i,jump=true){
  current=i;
  const item=chapters[i];
  $('part').textContent=item.label;
  $('instruction').textContent=item.note||(playingFilm?'Pick a chapter to jump directly to that angle. Click 1x for slow-motion.':'Drag the divider: left is Model A, right is Model B.');
  $('angles').textContent=playingFilm?'A · '+meta.labels[0]+'  |  B · '+meta.labels[1]:'Yaw '+item.yaw+'°  Pitch '+item.pitch+'°';
  $('a').src=item.A;$('b').src=item.B;
  $('a').alt='Model A · '+item.label;$('b').alt='Model B · '+item.label;
  $('detail').href=item.href;
  for(const [j,button] of Array.from($('list').children).entries()){
    pressed(button,j===i);
    if(j===i)reveal(button);
  }
  $('compare').dataset.selected=String(i);
  if(jump){
    film.currentTime=item.t;
    if(playingFilm)play(film);
  }
}
function mode(movie){
  playingFilm=movie;
  $('compare').classList.toggle('playing',movie);
  $('stillPanel').hidden=movie;$('filmPanel').hidden=!movie;
  pressed($('stillBtn'),!movie);pressed($('filmBtn'),movie);
  if(movie){orbit.pause();select(current);}
  else {film.pause();select(current,false);}
}
for(const [i,item] of chapters.entries()){
  const btn=document.createElement('button'),thumb=new Image(),label=document.createElement('span'),t=document.createElement('time');
  thumb.alt='';thumb.src=item.B;label.textContent=item.label;t.textContent=time(item.t);
  btn.title=item.label+' · '+time(item.t);
  btn.append(thumb,label,t);btn.onclick=()=>select(i);
  $('list').append(btn);
}
$('stillBtn').onclick=()=>mode(false);
$('filmBtn').onclick=()=>mode(true);
player(orbit,film,'orbit video');player(film,orbit,'comparison video');
ratio(50);
select(0,false);
if(!matchMedia('(prefers-reduced-motion: reduce)').matches)play(orbit);
document.addEventListener('visibilitychange',()=>{if(document.hidden){orbit.pause();film.pause();}});
new IntersectionObserver(entries=>{
  for(const e of entries)if(!e.isIntersecting)e.target.pause();
}).observe(orbit);
new ResizeObserver(()=>reveal($('list').children[current])).observe($('list'));
document.body.dataset.ready='true';
