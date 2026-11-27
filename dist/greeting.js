"use strict";

// IMG_9801 copy, corrected by the user's November 27 clarification.
// Local-hour boundaries and rare-egg frequency remain adjustable defaults.
const greetingConfig = {tokenThreshold:1000000};
let greetingTokens = 0;
function greetingForTime(date=new Date(),chance=Math.random()) {
  const hour=date.getHours();
  if(hour<6)return chance<0.1?'美国作息都没你牛逼':'熬夜 coding go go go!';
  if(hour>=21)return 'Let’s go!';
  if(greetingTokens>=greetingConfig.tokenThreshold)return 'Let’s go!';
  if(hour<8)return chance<0.2?'你说的对，但是':'早上好呀';
  if(hour<11)return chance<0.15?'就是今天……':chance<0.3?'今天要构建些什么呢？':'早上好呀';
  if(hour<12)return '今天要构建些什么呢？';
  if(hour<18)return chance<0.2?'今天要构建些什么呢？':'下午好呀';
  return chance<0.2?'今天要构建些什么呢？':'晚上好呀';
}
function refreshGreeting() {
  const heading=document.getElementById('greeting');
  if(!heading)return;
  const text=greetingForTime();
  heading.textContent=text;
  heading.classList.toggle('greeting-egg',text!=='今天要构建些什么呢？');
  heading.classList.toggle('greeting-long',text.length>18);
}
// The current UI has no inference backend. Consume only reported token usage,
// not context-window occupancy or a guessed token count from message length.
document.addEventListener('budian:usage',event=>{
  const total=Number(event.detail?.totalTokens);
  if(!Number.isFinite(total)||total<0)return;
  const crossed=greetingTokens<greetingConfig.tokenThreshold&&total>=greetingConfig.tokenThreshold;
  greetingTokens=total;
  if(crossed&&document.getElementById('app').classList.contains('home-mode'))refreshGreeting();
});
document.addEventListener('click',event=>{
  const action=event.target.closest('[data-do]')?.dataset.do;
  if(action==='new'||action==='home')refreshGreeting();
});
refreshGreeting();
let greetingHour=new Date().getHours();
setInterval(()=>{
  const hour=new Date().getHours();
  if(hour!==greetingHour){greetingHour=hour;refreshGreeting();}
},60000);
