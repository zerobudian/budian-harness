const stage=document.querySelector('svg'),eyes=stage.querySelector('#eyes'),status=document.getElementById('status');
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
let x=0,y=0,tx=0,ty=0,next=500,last=-10000,blinkStart=-10000,nextBlink=2300,speed=.035,prev=0;
const rand=(a,b)=>a+Math.random()*(b-a);
const points=[[37,0],[-37,0],[28,33],[-28,33],[27,-25],[-27,-25],[0,38],[0,-26],[0,0]];
let index=8;
function look(e){const r=stage.getBoundingClientRect();tx=Math.max(-38,Math.min(38,((e.clientX-r.left)/r.width-.5)*115));ty=Math.max(-26,Math.min(38,((e.clientY-r.top)/r.height-.3915789474)*110));last=performance.now();speed=.05;next=last+2600;}
stage.addEventListener('pointermove',look);
stage.addEventListener('pointerdown',e=>{stage.setPointerCapture(e.pointerId);look(e)});
function frame(t){
let dt=Math.min(40,t-(prev||t));prev=t;
let following=t-last<2000;
if(status)status.textContent=following?'Following':'Auto';
if(!following&&t>next){index=(index+1+Math.floor(Math.random()*8))%9;let p=points[index];tx=p[0];ty=p[1];speed=rand(.023,.045);next=t+rand(2000,3600);if(Math.random()<.18){tx=0;ty=0;next=t+rand(2600,4200);}}
if(t>nextBlink){blinkStart=t;nextBlink=t+rand(2800,6500);}
if(reduced.matches&&!following){tx=0;ty=0;}
let k=1-Math.pow(1-speed,dt/16.67);x+=(tx-x)*k;y+=(ty-y)*k;
let b=Math.max(0,1-Math.abs(t-blinkStart-140)/140);let s=reduced.matches?1:1-.94*b;
eyes.setAttribute('transform',`translate(${x} ${y}) translate(95 74.5) scale(1 ${s}) translate(-95 -74.5)`);
requestAnimationFrame(frame);}
requestAnimationFrame(frame);
