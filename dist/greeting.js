"use strict";

// IMG_9801 copy, corrected by the user's November 27 clarification.
// Local-hour boundaries and rare-egg frequency remain adjustable defaults.
const greetingConfig = {tokenThreshold:1000000};
let greetingTokens = 0;
function greetingForTime(date=new Date(),chance=Math.random()) {
  const hour=date.getHours();
  // 2026-12-05 定稿：0–6 美国作息/熬夜 Go Go Go!；6–8「你说的对，但是」；8–11 固定主标语（问号）；
  // 下午/晚上为「下午好呀/晚上好呀」；21–24「Let's Go!」；Tokens 巨量额外触发 Let's Go!（不覆盖 8–11 主标语）。
  if(hour<6)return chance<0.1?'美国作息都没你牛逼':'熬夜 coding Go Go Go!';
  // 2026-12-05 裁定：6–8 只允许「你说的对，但是」+ 明确占位，不得编造后半句。
  if(hour<8)return '你说的对，但是……（整句待补）';
  if(hour<12)return '今天要构建些什么呢？';
  if(greetingTokens>=greetingConfig.tokenThreshold)return 'Let\'s Go!';
  if(hour<18)return '下午好呀';
  if(hour<21)return '晚上好呀';
  return 'Let\'s Go!';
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
