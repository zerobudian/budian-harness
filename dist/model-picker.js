"use strict";

// The picker uses the configured model capabilities and stable provider IDs.
const quotaCache = new Map();
let pickerAnchor = null;
let quotaRequest = 0;
const goUsageEndpoint = 'https://opencode.ai/inference/go/v1/usage';
const effortLabels = {none:'关闭',minimal:'极低',low:'低',medium:'中',high:'高',xhigh:'极高',max:'最高',ultra:'最高'};
const effortParticleSeeds = [[4,21,2,.36],[9,73,3,.52],[15,45,2,.46],[21,18,3,.58],[27,62,2,.42],[33,34,2,.5],[39,79,3,.52],[45,23,2,.47],[51,55,3,.6],[57,16,2,.38],[63,70,3,.52],[69,41,2,.5],[75,22,3,.56],[81,61,2,.43],[87,32,3,.58],[93,76,2,.45]];

function effortParticleMarkup() {
  return effortParticleSeeds.map(([x,y,size,opacity],index)=>'<i style="--x:'+x+'%;--y:'+y+'%;--size:'+size+'px;--opacity:'+opacity+';--delay:-'+(index*.37).toFixed(2)+'s"></i>').join('');
}

function isGoProvider(provider) {
  return provider.id === 'opencode' || provider.preset === 'opencode-go' || /^opencode\s*go$/i.test(provider.name.trim());
}

function pickerModel() {
  const provider = providers[providerIndex];
  if (!provider.models.includes(model)) model = provider.models[0] || '';
  const levels = model ? configFor(model).efforts : [];
  efforts = [...levels];
  if (!levels.includes(effort)) effort = levels.at(-1) || '';
  return provider;
}

function providerMark(provider) {
  if(provider.id==='deepseek'||provider.preset==='deepseek')return '<img class="provider-mark official-dsh" src="assets/dsh.svg" alt="">';
  return isGoProvider(provider)
    ? '<img class="provider-mark official-opencode" src="assets/opencode.svg" alt="">'
    : '<span class="provider-initial" aria-hidden="true">'+escapeHTML(provider.name.slice(0,1).toUpperCase())+'</span>';
}

function pickerContents(provider) {
  const rangeIndex = Math.max(0,efforts.indexOf(effort));
  const percent = efforts.length < 2 ? 100 : rangeIndex/(efforts.length-1)*100;
  const effectLevel = effort === 'none' ? 0 : .2 + .8*percent/100;
  return '<section class="model-picker" role="dialog" aria-label="模型选择器">'+
    '<button type="button" class="picker-provider" data-do="picker-providers" aria-label="切换供应商">'+providerMark(provider)+'<span class="picker-provider-name">'+escapeHTML(provider.name)+'</span><span class="api-badge">API</span>'+icon('chevron')+'</button>'+
    '<div class="picker-models"><div class="picker-section-label">模型</div><div role="group" aria-label="可用模型">'+
      (provider.models.length ? provider.models.map(name=>'<button type="button" class="picker-model" data-do="picker-model" data-value="'+escapeHTML(name)+'" aria-pressed="'+(model===name)+'"><span>'+escapeHTML(name)+'</span>'+(configFor(name).image?'<span class="vision-badge">视觉</span>':'')+(model===name?icon('check'):'')+'</button>').join('') : '<p class="picker-empty">还没有模型</p>'+button('picker-settings','添加模型',undefined,'picker-add'))+
    '</div></div>'+
    (efforts.length?'<div class="picker-thinking"><div class="thinking-heading"><label for="effortRange">思考强度</label><output id="effortLabel" for="effortRange">'+escapeHTML(effortLabels[effort]||effort)+'</output></div><div class="thinking-slider '+(efforts.length>1&&rangeIndex===efforts.length-1?'is-maximum':'')+'" style="--progress:'+percent+'%;--intensity:'+effectLevel.toFixed(2)+'"><div class="thinking-track"><div class="thinking-fill"></div><div class="thinking-particles" aria-hidden="true">'+effortParticleMarkup()+'</div></div><div class="thinking-stops" aria-hidden="true">'+efforts.map((level,index)=>'<i style="left:calc('+(efforts.length<2?50:index/(efforts.length-1)*100)+'% + '+(efforts.length<2?0:15-30*index/(efforts.length-1))+'px)"></i>').join('')+'</div><span class="thinking-thumb" aria-hidden="true"></span><input id="effortRange" type="range" min="0" max="'+(efforts.length-1)+'" step="any" value="'+rangeIndex+'" aria-label="思考强度" aria-valuetext="'+escapeHTML(effortLabels[effort]||effort)+'" '+(efforts.length===1?'disabled':'')+'></div></div>':'<p class="picker-no-thinking">此模型未配置思考强度</p>')+
    (isGoProvider(provider)?'<section class="picker-quota" id="pickerQuota" aria-label="OpenCode Go 额度" aria-live="polite">'+quotaMarkup(provider)+'</section>':'')+'</section>';
}

function openModelPicker(anchor=$('modelControl')) {
  pickerAnchor = anchor;
  const provider = pickerModel();
  renderStrip();
  menu(anchor,pickerContents(provider));
  $('modelControl').setAttribute('aria-expanded','true');
  $('modelControl').setAttribute('aria-haspopup','dialog');
  document.querySelector('.picker-model[aria-pressed="true"]')?.focus({preventScroll:true});
  if(isGoProvider(provider)) refreshGoUsage(provider);
}

function openPickerProviders() {
  const content = '<section class="model-picker provider-picker" aria-label="选择供应商"><button type="button" class="picker-back" data-do="picker-back">'+icon('chevron')+'<span>供应商</span></button><div class="provider-list">'+
    providers.map((provider,index)=>'<button type="button" class="picker-provider-option" data-do="picker-provider" data-value="'+index+'" '+(provider.disabled?'disabled':'')+'>'+providerMark(provider)+'<span class="picker-provider-name">'+escapeHTML(provider.name)+(provider.disabled?'<small>已关闭</small>':'')+'</span><span class="api-badge">API</span>'+(index===providerIndex?icon('check'):'')+'</button>').join('')+'</div>'+button('picker-settings',icon('plus')+'管理供应商',undefined,'picker-manage')+'</section>';
  menu(pickerAnchor||$('modelControl'),content);
  document.querySelector('.picker-provider-option[data-value="'+providerIndex+'"]')?.focus({preventScroll:true});
}

function updatePickerEffort(value,live=false) {
  const raw = Math.min(efforts.length-1,Math.max(0,Number(value)));
  const index = Math.round(raw);
  if(!efforts[index])return;
  effort = efforts[index];
  const slider = document.querySelector('.thinking-slider');
  if(slider){
    const progress=efforts.length<2?1:(live?raw:index)/(efforts.length-1);
    slider.style.setProperty('--progress',progress*100+'%');
    slider.style.setProperty('--intensity',effort==='none'?'0':(.2+.8*progress).toFixed(2));
    slider.classList.toggle('is-maximum',efforts.length>1&&index===efforts.length-1);
    $('effortLabel').textContent=effortLabels[effort]||effort;
    if(!live)$('effortRange').value=String(index);
    $('effortRange').setAttribute('aria-valuetext',effortLabels[effort]||effort);
  }
  renderStrip();
}

function formatQuotaReset(resetAt) {
  const minutes = Math.max(0,Math.ceil((new Date(resetAt).getTime()-Date.now())/60000));
  if(!Number.isFinite(minutes))return '等待更新';
  if(minutes===0)return '即将重置';
  if(minutes>=1440)return Math.floor(minutes/1440)+'d '+Math.floor(minutes%1440/60)+'h 重置';
  return Math.floor(minutes/60)+'h '+minutes%60+'m 重置';
}

function exampleQuota() {
  const now = Date.now();
  return {rolling:{percent:0,resetsAt:new Date(now+135*60000)},weekly:{percent:0,resetsAt:new Date(now+63*3600000)},monthly:{percent:20,resetsAt:new Date(now+24*86400000)}};
}

function quotaMarkup(provider) {
  const record = quotaCache.get(provider.id);
  const demo = !provider.key;
  const usage = demo ? exampleQuota() : record?.usage;
  const rows = [['rolling','5h 窗口'],['weekly','周额度'],['monthly','月额度']].map(([key,label])=>{
    const meter = usage?.[key];
    const percent = meter ? Math.min(100,Math.max(0,Number(meter.percent))) : null;
    const tone = percent>=95?'limited':percent>=75?'warning':'';
    return '<div class="quota-row '+tone+'"><span class="quota-name">'+label+'</span><span class="quota-percent">'+(percent===null?'—':percent+'%')+'</span><span class="quota-bar" role="progressbar" aria-label="'+label+'已用额度" '+(percent===null?'':'aria-valuenow="'+percent+'"')+' aria-valuemin="0" aria-valuemax="100"><span style="width:'+(percent||0)+'%"></span></span><span class="quota-reset">'+(meter?formatQuotaReset(meter.resetsAt):'—')+'</span></div>';
  }).join('');
  let status = demo?'示例额度':record?.status==='loading'?'正在更新额度…':record?.status==='error'?record.message:'已用额度';
  return rows+'<div class="quota-footer"><span>'+escapeHTML(status)+'</span>'+button(demo?'picker-settings':'picker-quota-refresh',demo?'连接 API':'刷新',undefined,'quota-refresh')+'</div>';
}

function renderQuota(provider) {
  const target=$('pickerQuota');
  if(target&&providers[providerIndex]?.id===provider.id)target.innerHTML=quotaMarkup(provider);
}

async function refreshGoUsage(provider,force=false) {
  if(!provider.key)return;
  const requestKey=provider.key;
  const cached = quotaCache.get(provider.id);
  if(!force&&cached?.key===provider.key&&(cached.status==='loading'||Date.now()-cached.updatedAt<60000))return;
  const request = ++quotaRequest;
  const controller = new AbortController();
  const timeout = setTimeout(()=>controller.abort(),12000);
  quotaCache.set(provider.id,{...cached,status:'loading',request,key:requestKey});
  renderQuota(provider);
  try {
    const response = await fetch(goUsageEndpoint,{headers:{Authorization:'Bearer '+requestKey},signal:controller.signal,cache:'no-store',credentials:'omit',redirect:'error',referrerPolicy:'no-referrer'});
    if(!response.ok)throw new Error(response.status===401?'API Key 无效':response.status===403?'此 Key 未开通 Go 订阅':'额度查询失败，请重试');
    const payload = await response.json();
    const usage = payload.usage;
    if(!['rolling','weekly','monthly'].every(key=>usage?.[key]&&Number.isFinite(Number(usage[key].percent))&&Number.isFinite(Date.parse(usage[key].resetsAt))))throw new Error('额度数据暂不可用');
    if(quotaCache.get(provider.id)?.request!==request||provider.key!==requestKey)return;
    quotaCache.set(provider.id,{status:'ready',usage,updatedAt:Date.now(),key:requestKey});
  } catch(error) {
    if(quotaCache.get(provider.id)?.request!==request||provider.key!==requestKey)return;
    const known=['API Key 无效','此 Key 未开通 Go 订阅','额度查询失败，请重试','额度数据暂不可用'];
    quotaCache.set(provider.id,{status:'error',usage:cached?.key===requestKey?cached.usage:undefined,message:known.includes(error.message)?error.message:error.name==='AbortError'?'查询超时，请重试':'暂时无法连接额度接口',key:requestKey});
  } finally {
    clearTimeout(timeout);
    renderQuota(provider);
  }
}

function handleModelPickerAction(action,value,element) {
  if(!action.startsWith('picker-'))return false;
  if(action==='picker-providers')openPickerProviders();
  if(action==='picker-back')openModelPicker();
  if(action==='picker-provider'){
    const next=providers[Number(value)];
    if(next&&!next.disabled){providerIndex=Number(value);model=next.models[0]||'';openModelPicker();}
  }
  if(action==='picker-model'){
    if(providers[providerIndex].models.includes(value)){model=value;openModelPicker();}
  }
  if(action==='picker-settings'){settingsTab='模型';renderSettings();}
  if(action==='picker-quota-refresh')refreshGoUsage(providers[providerIndex],true);
  return true;
}

document.addEventListener('input',event=>{
  if(event.target.id==='effortRange')updatePickerEffort(event.target.value,true);
});
document.addEventListener('keydown',event=>{
  if(event.target.id==='effortRange'&&['ArrowLeft','ArrowDown','ArrowRight','ArrowUp','Home','End'].includes(event.key)){
    event.preventDefault();
    const current=efforts.indexOf(effort);
    const next=event.key==='Home'?0:event.key==='End'?efforts.length-1:current+(['ArrowRight','ArrowUp'].includes(event.key)?1:-1);
    updatePickerEffort(Math.max(0,Math.min(efforts.length-1,next)));
    return;
  }
  if(event.ctrlKey&&event.key.toLowerCase()==='t'&&!event.altKey&&!event.metaKey){
    event.preventDefault();
    if(!$('popover').hidden&&document.querySelector('.thinking-slider'))updatePickerEffort((efforts.indexOf(effort)+1)%efforts.length);
    else {openModelPicker();updatePickerEffort((efforts.indexOf(effort)+1)%efforts.length);}
  }
  if(event.key==='Escape'&&!$('popover').hidden&&$('popover').classList.contains('model-popover'))$('modelControl').focus();
});
window.addEventListener('resize',()=>{
  if(!$('popover').hidden&&$('popover').classList.contains('model-popover'))closeMenu();
});

// Track the finger directly, then settle on the nearest configured level.
document.addEventListener('pointerdown',event=>{
  const input=event.target.closest('#effortRange');
  if(!input||input.disabled||event.button!==0)return;
  event.preventDefault();
  const slider=input.closest('.thinking-slider');
  slider.classList.add('is-dragging');
  input.focus({preventScroll:true});
  input.setPointerCapture(event.pointerId);
  const update=e=>{
    const rect=slider.getBoundingClientRect();
    const thumb=parseFloat(getComputedStyle(slider).getPropertyValue('--thumb'))||26;
    const ratio=Math.max(0,Math.min(1,(e.clientX-rect.left-thumb/2)/(rect.width-thumb)));
    updatePickerEffort(ratio*(efforts.length-1),true);
  };
  const move=e=>update(e);
  const finish=e=>{update(e);updatePickerEffort(input.value);slider.classList.remove('is-dragging');input.removeEventListener('pointermove',move);input.removeEventListener('pointerup',finish);input.removeEventListener('pointercancel',cancel);};
  const cancel=()=>{updatePickerEffort(input.value);slider.classList.remove('is-dragging');input.removeEventListener('pointermove',move);input.removeEventListener('pointerup',finish);input.removeEventListener('pointercancel',cancel);};
  // Keep the native value synchronized so releasing settles on the live position.
  const liveMove=e=>{const rect=slider.getBoundingClientRect(),thumb=parseFloat(getComputedStyle(slider).getPropertyValue('--thumb'))||26;input.value=String(Math.max(0,Math.min(1,(e.clientX-rect.left-thumb/2)/(rect.width-thumb)))*(efforts.length-1));move(e);};
  input.addEventListener('pointermove',liveMove);
  const end=e=>{input.removeEventListener('pointermove',liveMove);finish(e);input.removeEventListener('pointerup',end);};
  input.addEventListener('pointerup',end,{once:true});
  input.addEventListener('pointercancel',()=>{input.removeEventListener('pointermove',liveMove);cancel();},{once:true});
  liveMove(event);
});
