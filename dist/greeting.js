"use strict";

// IMG_9801 copy, corrected by the user's November 27 clarification.
// Local-hour boundaries and rare-egg frequency remain adjustable defaults.
// 2026-12-05 final copy (zh) + English edition driven by <html lang>="en".
const greetingConfig = {tokenThreshold:1000000};
const GREETING_MIN_FONT_SIZE_PX = 20;
const GREETING_MAX_FONT_SIZE_PX = 30;
let greetingFitObserver = null;
let greetingTokens = 0;

// 英文版彩蛋（2026-12-05 用户授权英文版；结构/时段与中文定稿一一对应，
// 深夜与 Let's Go! 本就是英文原样保留）。
const GREETING_EN = {
  early:   'Even the US timezone bows to you',
  lateNight:'Late-night coding Go Go Go!',
  dawn:    "You're right, but…",
  slogan:  'What shall we build today?',
  afternoon:'Good afternoon!',
  evening: 'Good evening!',
  go:      "Let's Go!",
};

// 2026 圣诞限时欢迎词：仅 12/24、12/25 两个本地自然日显示（见 holiday.js）。
const GREETING_CHRISTMAS = {
  zh: {
    24: '平安夜快乐 ٩(ˊᗜˋ*)و🎄🎁',
    25: '圣诞快乐呀 (｡･ω･)ﾉ🔔',
  },
  en: {
    24: 'Christmas Eve ٩(ˊᗜˋ*)و🎄🎁',
    25: 'Merry Christmas (｡･ω･)ﾉ🔔',
  },
};

// 2027 元旦限时欢迎词：仅 2026-12-31、2027-01-01 两个本地自然日显示（见 holiday.js）。
const GREETING_NEW_YEAR = {
  zh: {
    31: '跨年快乐呀 (｡･ω･)ﾉ🎆',
    1: '元旦快乐呀 (｡･ω･)ﾉ✨',
  },
  en: {
    31: "New Year's Eve (｡･ω･)ﾉ🎆",
    1: 'Happy New Year (｡･ω･)ﾉ✨',
  },
};

function greetingLanguage() {
  try {
    return (document.documentElement.lang || 'zh').toLowerCase().startsWith('en') ? 'en' : 'zh';
  } catch (_) { return 'zh'; }
}

function christmasGreeting(date,english){
  if(!date||typeof date.getDate!=='function')return '';
  const day=date.getDate();
  const on=window.budianHoliday&&typeof window.budianHoliday.isChristmas==='function'
    ?window.budianHoliday.isChristmas(date)
    :date.getFullYear()===2026&&date.getMonth()===11&&(day===24||day===25);
  if(!on)return '';
  return GREETING_CHRISTMAS[english?'en':'zh'][day]||'';
}

function newYearGreeting(date,english){
  if(!date||typeof date.getDate!=='function')return '';
  const day=date.getDate();
  const on=window.budianHoliday&&typeof window.budianHoliday.isNewYear==='function'
    ?window.budianHoliday.isNewYear(date)
    :(date.getFullYear()===2026&&date.getMonth()===11&&day===31)
      ||(date.getFullYear()===2027&&date.getMonth()===0&&day===1);
  if(!on)return '';
  return GREETING_NEW_YEAR[english?'en':'zh'][day]||'';
}

function greetingForTime(date=new Date(),chance=Math.random()) {
  const hour=date.getHours();
  const english=greetingLanguage()==='en';
  const christmas=christmasGreeting(date,english);
  if(christmas)return christmas;
  const newYear=newYearGreeting(date,english);
  if(newYear)return newYear;
  if(english){
    if(hour<6)return chance<0.1?GREETING_EN.early:GREETING_EN.lateNight;
    if(hour<8)return GREETING_EN.dawn;
    if(hour<12)return GREETING_EN.slogan;
    if(greetingTokens>=greetingConfig.tokenThreshold)return GREETING_EN.go;
    if(hour<18)return GREETING_EN.afternoon;
    if(hour<21)return GREETING_EN.evening;
    return GREETING_EN.go;
  }
  // 2026-12-05 定稿：0–6 美国作息/熬夜 Go Go Go!；6–8「你说的对，但是」；8–11 固定主标语（问号）；
  // 下午/晚上为「下午好呀/晚上好呀」；21–24「Let's Go!」；Tokens 巨量额外触发 Let's Go!（不覆盖 8–11 主标语）。
  if(hour<6)return chance<0.1?'美国作息都没你牛逼':'熬夜 coding Go Go Go!';
  // 2026-12-05 用户定稿：6–8「你说的对，但是」是原神梗，本身完整，不加占位、不编后半句。
  if(hour<8)return '你说的对，但是';
  if(hour<12)return '今天要构建些什么呢？';
  if(greetingTokens>=greetingConfig.tokenThreshold)return 'Let\'s Go!';
  if(hour<18)return '下午好呀';
  if(hour<21)return '晚上好呀';
  return 'Let\'s Go!';
}
function refreshGreeting() {
  const heading=document.getElementById('greeting');
  if(!heading)return;
  const now=new Date();
  if(window.budianHoliday&&typeof window.budianHoliday.sync==='function')window.budianHoliday.sync(now);
  const text=greetingForTime(now);
  const measure=heading.querySelector('.greeting-measure');
  const visible=heading.querySelector('.greeting-visible');
  if(measure&&visible){
    measure.textContent=text;
    visible.textContent=text;
  }else{
    heading.textContent=text;
  }
  const slogan=greetingLanguage()==='en'?GREETING_EN.slogan:'今天要构建些什么呢？';
  heading.classList.toggle('greeting-egg',text!==slogan);
  heading.classList.toggle('greeting-long',text.length>18);
  heading.classList.toggle('greeting-christmas',!!christmasGreeting(now,greetingLanguage()==='en'));
  heading.classList.toggle('greeting-newyear',!!newYearGreeting(now,greetingLanguage()==='en'));
  fitHomeGreeting();
}
// 首页问候在 20–30px 之间自适应：用隐藏的 30px 单行量测 span 取自然宽度，
// 再按可用宽度换算。文案与时段逻辑仍完全由 greetingForTime/refreshGreeting 决定。
function fitHomeGreeting(){
  const heading=document.getElementById('greeting');
  const app=document.getElementById('app');
  const home=document.getElementById('home');
  if(!heading||!app||!home||home.hidden||!app.classList.contains('home-mode'))return;
  const measure=heading.querySelector('.greeting-measure');
  if(!measure)return;
  const style=getComputedStyle(heading);
  const horizontalPadding=(parseFloat(style.paddingLeft)||0)+(parseFloat(style.paddingRight)||0);
  const available=heading.clientWidth-horizontalPadding;
  const natural=measure.getBoundingClientRect().width;
  if(!(available>0)||!(natural>0))return;
  const fitted=Math.floor(GREETING_MAX_FONT_SIZE_PX*available/natural);
  const size=Math.max(
    GREETING_MIN_FONT_SIZE_PX,
    Math.min(GREETING_MAX_FONT_SIZE_PX, fitted)
  );
  heading.style.setProperty('--zd-greeting-font-size',size+'px');
}
window.fitHomeGreeting=fitHomeGreeting;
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
// 语言切换后立即刷新彩蛋（settings-page 的 choose-language 只改 <html lang>）。
let greetingLang=greetingLanguage();
document.addEventListener('budian:language',()=>{greetingLang=greetingLanguage();refreshGreeting();});
// 字体加载、容器宽度变化（侧栏/检查器开合、窗口缩放）都重新拟合。
function initializeGreetingFit(){
  const home=document.getElementById('home');
  if(home&&typeof ResizeObserver==='function'){
    let lastWidth=-1;
    greetingFitObserver=new ResizeObserver(()=>{
      const width=home.clientWidth;
      if(width===lastWidth)return;
      lastWidth=width;
      fitHomeGreeting();
    });
    greetingFitObserver.observe(home);
  }
  window.addEventListener('resize',fitHomeGreeting);
  if(document.fonts&&document.fonts.ready){
    document.fonts.ready.then(fitHomeGreeting).catch(()=>{});
  }
}
initializeGreetingFit();
refreshGreeting();
let greetingHour=new Date().getHours();
setInterval(()=>{
  const hour=new Date().getHours();
  if(hour!==greetingHour){greetingHour=hour;refreshGreeting();}
},60000);
