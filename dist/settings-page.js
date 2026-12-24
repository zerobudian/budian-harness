"use strict";

// i18n：设置页全部界面文案的英文词典（key 为中文原文；zh 为默认语言时 t() 原样返回）。
// i18n.js 是首个 defer 脚本，先于本文件执行，这里可直接调用注册。
if (typeof i18nRegister === 'function') i18nRegister({
  // 标签页（内部标识符仍是中文原文，仅在展示点套 t()）与基础设置
  '基础':'Basics','模型':'Models','关于':'About','设置分类':'Settings sections','基础设置':'Basic settings',
  '版本更新':'Version updates','检查与管理更新':'Check and manage updates','检查更新':'Check for updates',
  '手动更新':'Manual update','尚未检查更新':'Not checked yet','上次检查：{time}':'Last checked: {time}',
  '发现新版本 {version}':'New version {version}','已跳过版本 {version}':'Skipped version {version}',
  '已跳过此版本':'Skipped this version','正在检查更新…':'Checking for updates…','已是最新版本':'You are up to date',
  '当前版本：{current} → {latest}':'Current: {current} → {latest}','发布日期：{date}':'Released: {date}',
  '更新日志':'Changelog','暂无更新说明':'No release notes','更新':'Update','跳过此版本':'Skip this version',
  '此版本已被跳过；你仍可手动更新。':'This version was skipped; you can still update manually.',
  '更新会下载源码并校验 sha256，随后重启本地服务；当前对话页面会短暂断开。':'The update downloads source and verifies sha256, then restarts the local service; this page will disconnect briefly.',
  '前往 GitHub 下载':'Download from GitHub',
  '当前运行方式无法自动更新；请前往 GitHub Releases 下载并安装新版本。':'This build cannot update itself; download and install the new version from GitHub Releases.',
  '正在更新':'Updating','正在启动更新维护进程…':'Starting the update maintenance process…',
  '正在拉取源码并校验 sha256…':'Pulling source and verifying sha256…','校验通过，正在应用更新…':'Verified; applying the update…',
  '更新已应用，正在重启服务…':'Update applied; restarting the service…',
  '更新完成，正在重新加载…':'Update complete; reloading…','服务正在重启…':'Service is restarting…',
  '更新失败':'Update failed','更新状态':'Update status',
  '检查更新失败：{detail}':'Update check failed: {detail}',
  '无法连接更新服务，请稍后重试':'Unable to reach the update service; try again later',
  '更新等待超时':'Timed out waiting for the update',
  '界面语言':'Interface language','切换语言后会刷新页面，全部界面文案随之切换。':'Switching language reloads the page and updates all interface text.',
  '主题':'Theme','选择主题':'Choose theme','跟随系统':'Follow system','浅色':'Light','深色':'Dark',
  '自定义指令':'Custom instructions','记录你的工作偏好…':'Capture your work preferences…',
  '离开输入框后自动保存到本机，并注入系统提示。':'Saved to this device when you leave the field, then injected into the system prompt.',
  '自定义指令已保存':'Custom instructions saved','自定义指令保存失败':'Failed to save custom instructions',
  '快捷指令':'Quick commands','触发词':'Trigger','提示词':'Prompt','例如 review':'e.g. review',
  '在输入框输入 # 弹出快捷指令列表，选择后把整段提示词加入输入框。预设可单独启用或关闭。':'Type # in the input to open quick commands; choosing one inserts its full prompt. Presets can be enabled or disabled individually.',
  '删除':'Delete','添加快捷指令':'Add quick command','选择后加入输入框的完整提示词':'Full prompt inserted when selected',
  '还没有快捷指令，添加一个吧。':'No quick commands yet. Add one below.',
  '启用快捷指令 {trigger}':'Enable quick command {trigger}','关闭快捷指令 {trigger}':'Disable quick command {trigger}',
  '删除快捷指令 {trigger}':'Delete quick command {trigger}',
  '请填写触发词和提示词':'Enter both a trigger and a prompt',
  '触发词只能包含不含空格和 # 的连续字符':'Trigger must be a single word without spaces or #',
  '此触发词已存在':'That trigger already exists','提示词不能超过 8000 字':'Prompt must be at most 8000 characters',
  '快捷指令已保存':'Quick commands saved','快捷指令保存失败':'Failed to save quick commands',
  '快捷指令已启用':'Quick command enabled','快捷指令已关闭':'Quick command disabled',
  '快捷指令已添加':'Quick command added','快捷指令已删除':'Quick command deleted',
  '重新查看首次引导':'Replay first-run guide',
  // 小蓝桌宠
  '外观':'Appearance','小蓝桌宠':'Xiaolan desktop pet','小蓝桌宠设置':'Xiaolan desktop pet settings',
  '显示小蓝；桌面版为原生桌宠，网页版在页面内显示并可拖动位置；关闭后隐藏。':'Shows Xiaolan; the desktop app uses the native pet, and the web version shows it in the page with dragging; off hides it.',
  '大小':'Size','气泡':'Speech bubble','减少动态':'Reduce motion',
  '桌宠说话时显示文字气泡。':'Shows text bubbles when the pet speaks.',
  '默认跟随系统；手动调整后以你的选择为准。':'Follows the system by default; once adjusted, your choice is used.',
  '已手动设置；可点“跟随系统”恢复。':'Manually set; use Follow system to restore.',
  '自动休息':'Auto rest','1 分钟':'1 minute','3 分钟':'3 minutes','5 分钟':'5 minutes',
  '重置位置':'Reset position','恢复默认值':'Restore defaults','完成':'Done',
  '恢复默认值只重置大小、气泡、动态与自动休息，不会改变桌宠开关。':'Restoring defaults only resets size, bubble, motion and auto rest; it never changes the pet switch.',
  '已恢复默认值':'Defaults restored','位置已重置':'Position reset',
  // 全局缓存预热
  '全局缓存预热':'Global cache prewarm',
  '部分供应商会很快丢弃 KV 缓存；开启后每 5 分钟发送一个很小的 OK 请求，让最近用过的对话缓存保持活跃；会消耗少量 token。':'Some providers drop the KV cache quickly. When on, a tiny OK request is sent every 5 minutes to keep recently used chats warm; uses a small amount of tokens.',
  '已开启全局缓存预热':'Global cache prewarm enabled','已关闭全局缓存预热':'Global cache prewarm disabled',
  '无法读取缓存预热状态。':'Cannot read cache prewarm status.','保存失败：{detail}':'Save failed: {detail}',
  // 供应商与模型
  '供应商与模型':'Providers & models','共消耗 Tokens':'Total tokens used','查看用量统计':'View usage statistics',
  '仅统计本地保留、具备用量数据的模型步骤；不含模拟运行，也不是供应商额度。':'Counts only locally kept model steps with usage data; excludes mock runs and is not your provider quota.',
  '正在读取…':'Loading…','不可用':'Unavailable','暂无可统计记录':'No counted records yet',
  '正在读取后端配置…':'Loading backend configuration…',
  '静态预览不连接供应商，也不会接收或保存 API Key。':'Static preview connects to no provider and never receives or stores API keys.',
  '无法读取后端供应商配置。':'Cannot read backend provider configuration.','重新读取':'Retry','新供应商':'New provider',
  '当前后端使用此处的供应商配置。保存并不验证供应商连通性；部分运行设置可能需重启后端。':'The backend uses these provider settings. Saving does not verify connectivity; some runtime settings may need a backend restart.',
  '当前使用{mode}模式。此处保存的供应商及 Key 仅在以 router 模式启动时参与路由，不会更改当前运行配置。':'Currently running in {mode} mode. Providers and keys saved here only join routing when the backend starts in router mode; they do not change the current running configuration.',
  '供应商':'Providers','已关闭':'Disabled','添加供应商':'Add provider','尚未配置供应商。':'No provider configured yet.',
  '预设':'Preset','自定义供应商':'Custom provider',
  '供应商名称':'Provider name','默认协议':'Default protocol','继承供应商协议':'Inherit provider protocol',
  '输入 API Key':'Enter API key','留空保留后端现有 Key':'Leave blank to keep the stored key',
  '显示输入的 API Key':'Show entered API key','隐藏输入的 API Key':'Hide entered API key',
  '查看已保存 Key':'View stored key','前往供应商获取 API Key ↗':'Get an API key from the provider ↗',
  '模型 · {count}':'Models · {count}','上下文窗口':'Context window','{size} 上下文':'{size} context',
  '设置':'Settings','添加模型':'Add model','取消':'Cancel','保存':'Save',
  '已启用':'On','未启用':'Off','启用此模型':'Enable this model',
  '关闭后不会出现在模型选择器，但仍保存在供应商配置中。':'When off, it is hidden from the model picker but stays in the provider configuration.',
  'OpenCode Go 不提供原生搜索。网页搜索工具需要后端单独配置 DeepSeek Key。':'OpenCode Go does not offer native search. The web-search tool needs a separately configured DeepSeek key.',
  '仅 DeepSeek 官方 API 主机支持原生搜索。':'Only the official DeepSeek API host supports native search.',
  '原生搜索使用 DeepSeek 官方 API。':'Native search uses the official DeepSeek API.',
  '模型设置':'Model settings','填写供应商公布的 Token 上限':"Enter the provider's published token limit",
  '模型名不变，已静默升级至 DeepSeek-v4.1-1214；1M 上下文、384K 最大输出、128K 思考预算，支持图文输入；并行工具调用大幅降低端到端（e2e）耗时。':'The model name is unchanged; silently upgraded to DeepSeek-v4.1-1214. Supports 1M context, 384K max output, a 128K thinking budget, and image input. Parallel tool calls significantly reduce end-to-end (e2e) time.',
  'MiniMax 自部署 DeepSeek V4.1 Flash（1214）已上线，官方 API 全量开放；1M 上下文、图文输入、可开关思考；并行工具调用大幅降低端到端（e2e）耗时。':'MiniMax self-hosted DeepSeek V4.1 Flash (1214) is live, with its official API fully available. Supports 1M context, image input, and toggleable thinking. Parallel tool calls significantly reduce end-to-end (e2e) time.',
  '节约模式 · 384K':'Economy mode · 384K',
  '开启后把上下文上限压到 384K；关闭后恢复原上限。':'Caps the context window at 384K; turn it off to restore the original limit.',
  '该模型上限低于 384K，保持原值':'This model already has a limit below 384K; its original value is kept.',
  '原 {size}':'was {size}',
  '模型协议':'Model protocol','图片理解':'Image understanding','原生搜索':'Native search','高级配置':'Advanced',
  '按供应商支持的顺序填写思考档位，至少保留一档。可拖动或用箭头调整顺序。':'List thinking tiers in the order the provider supports; keep at least one. Drag or use the arrows to reorder.',
  '思考档位':'Thinking tier','填写供应商支持的档位':'Enter a tier the provider supports','添加':'Add','保存模型':'Save model',
  '向前移动 {level}':'Move {level} up','向后移动 {level}':'Move {level} down','删除 {level}':'Delete {level}',
  '已保存的 API Key':'Stored API key','仅在此窗口临时显示；关闭后清除。':'Shown only in this dialog; cleared when closed.','关闭':'Close',
  '后端没有可查看的已保存 Key':'No stored key to view on the backend','无法读取已保存 Key':'Could not read the stored key',
  '关闭供应商':'Disable provider','启用供应商':'Enable provider','删除供应商':'Delete provider',
  '确认删除供应商':'Confirm provider deletion',
  '删除供应商“{name}”会同时移除其配置和已保存的 API Key，且无法撤销。':'Deleting provider "{name}" also removes its configuration and stored API key; this cannot be undone.',
  '已删除后端供应商配置':'Backend provider removed','已启用后端供应商配置':'Backend provider enabled','已关闭后端供应商配置':'Backend provider disabled',
  '无法删除后端供应商配置':'Could not remove backend provider','无法更新后端供应商状态':'Could not update backend provider state',
  '请输入供应商名称':'Enter a provider name','请输入有效的 HTTP(S) Base URL':'Enter a valid HTTP(S) base URL',
  '后端拒绝配置，请检查供应商与模型字段':'Backend rejected the configuration; check provider and model fields',
  '后端保存失败，请重试':'Backend save failed; try again','供应商配置已保存到后端':'Provider configuration saved to backend',
  '无法刷新供应商配置，请重试':'Could not refresh provider configuration; try again',
  '供应商配置已被其他窗口修改，请刷新后重试':'Provider configuration changed in another window; refresh and try again',
  '确认更换 Base URL':'Confirm Base URL change',
  '更换 Base URL 后，已保存的 API Key 会随请求发送到新地址，请确认是否继续保存。\n旧：{old}\n新：{new}':'Changing the Base URL will send the stored API key to the new address. Save anyway?\nOld: {old}\nNew: {new}',
  '确认保存':'Save anyway',
  'Base URL 已更改，已保存的 API Key 将发送到新地址；如非有意，请重新填写 Key。':'Base URL changed; the stored API key will be sent to the new address. If this was not intended, enter a new key.',
  '请输入模型名称':'Enter a model name','请输入有效的上下文窗口':'Enter a valid context window',
  '请按模型能力至少配置一个思考档位':'Configure at least one thinking tier',
  '此供应商已配置同名模型':'This provider already has a model with that name',
  '模型已加入草稿，保存供应商后生效':'Model added to draft; takes effect when the provider is saved',
  // Skill 与 Agents
  'Skill 已安装：{name}':'Skill installed: {name}','安装失败：{detail}':'Install failed: {detail}',
  '尚未安装 Skill。':'No skills installed.',
  '由后端管理，设置页不能开启或关闭协作。':'Managed by the backend; the settings page cannot toggle collaboration.',
  '子代理并发上限':'Sub-agent concurrency cap',
  '后端默认每个主会话最多 8 个活动子代理，此处不可修改。':'The backend allows up to 8 active sub-agents per main session; not editable here.',
  '安装 SKILL.md 或 .zip；模型与用户都可使用已安装的 Skill。':'Install SKILL.md or .zip; installed skills are usable by both models and users.',
  '安装 Skill':'Install skill','正在读取已安装 Skill…':'Loading installed skills…',
  '协作与运行环境':'Collaboration & runtime','子代理权限':'Sub-agent permissions',
  '由启动它的主代理按任务选择。':'Chosen by the spawning main agent per task.',
  '工作区':'Workspace','代理共享当前工作区，便于协作与交接。':'Agents share the current workspace for collaboration and handoff.',
  '系统环境':'System environment','可用命令与既有 CLI 登录态取决于后端运行环境。':'Available commands and existing CLI sessions depend on the backend runtime.',
  '代理通信':'Agent messaging','运行中的代理可向主代理或其他代理发送消息。':'Running agents can message the main agent or other agents.',
  // 关于
  '让想法，开始构建。':'Let ideas start building.','用户协议':'User Agreement','使用条款与约定 · 正式版':'Terms of use · official release',
  '正式版 · 版本 {version}':'Official release · Version {version}',
  '联系我们':'Contact us',
  '使用体验与建议':'Feedback & suggestions','分享你对产品的想法':'Share your thoughts on the product',
  'Bug 反馈':'Bug report','告诉我们遇到的问题':'Tell us what went wrong',
  'GitHub 仓库':'GitHub repository',
  '项目官网':'Project website','访问 budian harness 官方网站':'Visit the budian harness website',
  '官方网站':'Official website','budian harness 官网':'budian harness website','将在新标签页打开':'Opens in a new tab',
  // 用户协议正文（正式版，逐节如实翻译）
  '正式版 · 更新日期：2026年12月16日 · 版本 {version}':'Official release · Updated December 16, 2026 · version {version}',
  '一、协议说明':'1. About this agreement',
  '本协议为 budian harness（以下简称“本产品”）用户协议的正式版。使用本产品前，请阅读并理解本协议全部内容；开始使用本产品，即表示你同意受本协议约束。如不同意，请停止使用。':'This is the official User Agreement for budian harness (the "Product"). Read and understand it in full before using the Product; by starting to use the Product, you agree to be bound by this agreement. If you do not agree, please stop using the Product.',
  '二、合法使用与用户确认':'2. Lawful use and user confirmation',
  '请合法使用本产品，并遵守适用的法律法规及第三方服务条款。你需要确认自己有权访问和处理所选择的文件、工作区与账号。':'Use the Product lawfully and comply with applicable laws, regulations, and third-party service terms. You must confirm that you are entitled to access and process the files, workspaces, and accounts you select.',
  '三、用户责任':'3. User responsibility',
  '你需要对授权代理执行的操作以及使用生成结果的方式负责。请在执行重要操作前后检查相关文件、命令与生成结果；本产品按现状提供，不保证模型输出准确、完整。':'You are responsible for the operations you authorize the agent to perform and for how you use generated results. Review relevant files, commands, and generated results before and after important operations; the Product is provided as-is and does not guarantee that model output is accurate or complete.',
  '四、代理与工具':'4. Agents and tools',
  '代理可能读取或修改文件、执行命令和访问网络。请根据任务选择权限，并检查重要操作及生成结果；你应对自己授权的操作负责。':'Agents may read or modify files, run commands, and access the network. Choose permissions per task and review important actions and generated results; you are responsible for the operations you authorize.',
  '五、模型与第三方服务':'5. Models and third-party services',
  '你可以连接自己的模型供应商。相关服务、使用额度和数据处理受对应供应商的条款约束；请妥善管理 API Key 与登录凭据。':"You can connect your own model providers. The related services, usage quotas, and data handling are governed by each provider's terms; manage your API keys and credentials with care.",
  '六、适用法律与用户权利':'6. Applicable law and user rights',
  '本产品的使用应遵守你所在地适用的法律法规。若本协议与适用法律中的强制性规定冲突，以该规定为准；本协议不排除或限制法律赋予你的消费者、隐私及其他不可放弃的权利。':'Use of this Product must comply with the laws and regulations applicable in your jurisdiction. If this agreement conflicts with mandatory provisions of applicable law, those provisions prevail; this agreement does not exclude or limit your consumer, privacy, or other inalienable rights granted by law.',
  '七、免责声明与责任限制':'7. Disclaimer and limitation of liability',
  '在法律允许的最大范围内，本产品按“现状”和“可用状态”提供，不保证模型输出准确完整、工具执行持续可用或适合特定用途。对于模型生成内容、你授权的文件与命令操作、第三方服务、网络或系统故障及不可抗力造成的损失，我们在法律允许免责的范围内概不负责；依法不得免除或限制的责任除外。':'To the fullest extent permitted by law, the Product is provided "as is" and "as available", with no warranty that model outputs are accurate or complete, that tool execution stays available, or that it fits any particular purpose. To the extent permitted by law, we accept no liability for losses caused by model-generated content, the file and command operations you authorize, third-party services, network or system failures, or force majeure; liabilities that cannot be excluded or limited by law remain unaffected.',
  '八、反馈与联系':'8. Feedback and contact',
  '如有使用体验建议、问题或疑问，可通过关于页面提供的邮箱联系我们。':'For feedback, suggestions, or questions, contact us via the email address on the About page.',
  // API 设置引导
  '正在确认后端运行模式…':'Confirming backend mode…',
  '在供应商设置中添加你的 API 和模型；保存配置不会验证连接。':'Add your API and models in provider settings; saving does not verify connectivity.',
  '当前为静态预览，不接收 API Key 或调用真实供应商。':'Static preview: no API keys are accepted and no real provider is called.',
  '当前使用模拟后端，不需要 API Key，也不调用真实供应商。':'Mock backend: no API key needed and no real provider is called.',
  '后端已配置凭据；不需要在此输入。':'Backend credentials configured; nothing to enter here.',
  '后端尚未配置凭据，请在后端启动环境中配置。':'Backend has no credentials yet; configure them in the backend launch environment.',
  '无法确认后端运行模式，请检查后端后再配置供应商。':'Cannot confirm backend mode; check the backend before configuring providers.',
  '开始使用 · 1 / 1':'Get started · 1 / 1','配置供应商与模型':'Configure providers & models','开始使用 Budian':'Get started with Budian','添加一个 API 以使用':'Add an API to get started','跳过':'Skip',
  '打开供应商设置':'Open provider settings','先逛逛，稍后设置':'Look around first','进入工作区':'Enter the workspace',
  '已配置供应商：{names}。保存配置不代表已验证连接。':'Configured providers: {names}. Configuration does not verify connectivity.',
  '选择供应商':'Choose a provider','返回':'Back','继续使用':'Continue','添加其他供应商':'Add another provider'
});

// 版本号只从这里读取，设置页与关于页共用同一份展示文案。
const APP_VERSION='1.3.2-1224';
function releaseVersionText(){return t('正式版 · 版本 {version}',{version:APP_VERSION});}

// 语言触发器显示当前界面语言（简体中文 / English 是菜单专有名词，不进词典）。
if (typeof budianLang === 'function' && typeof basicSettings !== 'undefined') basicSettings.language = budianLang()==='en' ? 'English' : '简体中文';

let settingsDraft=null;
let settingsSelectedProviderId=null;
const providerDraftCache=new Map();
const providerDraftStates=new Map();
let settingsReturnFocus=null;
let settingsBusy=false;
let providerRebindResolver=null;
let providerDeleteResolver=null;
let basicSettingsSaveChain=Promise.resolve(true);
let basicSettingsSaveSeq=0;
let basicSettingsSavedInstruction=null;
let basicSettingsDirty=false;
let basicSettingsLastQueuedValue=null;
let basicSettingsLoadPromise=null;
let basicSettingsLoadStarted=false;
let quickCommandsBusy=false;
let setupProviderEditing=false;
let modelEditLevels=[];
let draggedSettingLevel=null;
let tokenUsage={state:'unavailable'};
const providerPresetDefinitions={
  deepseek:{name:'DeepSeek',base_url:'https://api.deepseek.com',models:['deepseek-flash'],keyUrl:'https://platform.deepseek.com/api_keys'},
  'opencode-go':{name:'OpenCode Go',base_url:'https://opencode.ai/inference/go',models:[...openCodeGoPresetModels],keyUrl:'https://opencode.ai/go'},
  // 国内站/国外站是同一家供应商的两套端点，Key 也各自申请；站点不同不建两个供应商，
  // 选站后只决定 base_url，模型列表共用。
  glm:{name:'GLM',models:['glm-5.4','glm-5.3-flash'],keyUrl:'https://bigmodel.cn/usercenter/proj-mgmt/apikeys',
    sites:[{id:'cn',label:'国内站',base_url:'https://open.bigmodel.cn/api/paas/v4'},
           {id:'global',label:'国外站',base_url:'https://api.z.ai/api/paas/v4'}]},
  minimax:{name:'MiniMax',models:['MiniMax-M4','DeepSeek-Flash'],keyUrl:'https://platform.minimaxi.com/user-center/basic-information/interface-key',
    sites:[{id:'cn',label:'国内站',base_url:'https://api.minimax.cn/v1'},
           {id:'global',label:'国外站',base_url:'https://api.minimax.io/v1'}]},
  // M Plan 订阅走 Anthropic 兼容端点（与按量计费的 /v1 端点不同），Key 是订阅 Key（sk-cp-…），
  // 与按量计费 Key 不通用；模型能力与 MiniMax 预设保持一致。
  'minimax-mplan':{name:'MiniMax M Plan',models:['MiniMax-M4','DeepSeek-Flash'],keyUrl:'https://platform.minimaxi.com/console/plan',protocol:'anthropic-messages',
    sites:[{id:'cn',label:'国内站',base_url:'https://api.minimax.cn/anthropic'},
           {id:'global',label:'国外站',base_url:'https://api.minimax.io/anthropic'}]},
  custom:{name:'',base_url:'',models:[]}
};
const settingsProtocols={'openai-chat':'OpenAI Chat','openai-responses':'OpenAI Responses','anthropic-messages':'Anthropic Messages'};

function openProviderPresetMenu(anchor){
  menu(anchor,'<div class="provider-preset-menu"><div class="preset-caption">'+t('添加供应商')+'</div>'+[['deepseek','DeepSeek',t('预设')],['opencode-go','OpenCode Go',t('预设')],['glm','GLM',t('预设')],['minimax','MiniMax',t('预设')],['minimax-mplan','MiniMax M Plan',t('预设')],['custom',t('自定义供应商'),'']].map(([id,name,tag])=>button('choose-preset','<span>'+name+'</span><small>'+tag+'</small>',id,'preset-option')).join('')+'</div>');
}
const ECONOMY_CONTEXT_LIMIT=384_000;

// 节约模式只压低、不抬高：原上限低于 384K 时仍是原值。
function modelEffectiveContext(model){
  const context=Number(model?.context);
  if(!Number.isFinite(context)||context<=0)return context;
  return model?.economy_context===true?Math.min(context,ECONOMY_CONTEXT_LIMIT):context;
}

function modelContextMarkup(model){
  const original=Number(model?.context);
  if(!Number.isFinite(original)||original<=0)return '';
  const effective=modelEffectiveContext(model);
  let text=t('{size} 上下文',{size:formatContextWindow(effective)});
  if(model.economy_context===true&&effective!==original)text+=' · '+t('原 {size}',{size:formatContextWindow(original)});
  return '<small class="model-context" title="'+t('上下文窗口')+'">'+text+'</small>';
}

function modelEconomyMarkup(model,index){
  const on=model?.economy_context===true;
  return '<button type="button" class="secondary model-economy-toggle" data-do="toggle-economy" data-value="'+index+'" aria-pressed="'+on+'" title="'+t('开启后把上下文上限压到 384K；关闭后恢复原上限。')+'">'+(on?icon('check'):'')+t('节约模式 · 384K')+'</button>';
}

function modelRowMarkup(model,index){
  const below=Number(model.context)>0&&Number(model.context)<ECONOMY_CONTEXT_LIMIT;
  const note=model.economy_context===true&&below?'<small class="model-economy-note">'+t('该模型上限低于 384K，保持原值')+'</small>':'';
  const off=model.enabled===false;
  return '<div class="model-settings-row"><strong>'+escapeHTML(model.id)+'</strong><small class="model-enabled-state'+(off?' off':'')+'">'+t(off?'未启用':'已启用')+'</small>'+modelContextMarkup(model)+modelEconomyMarkup(model,index)+button('edit-model',t('设置'),index,'secondary')+button('delete-model',icon('x'),index,'icon-btn')+note+'</div>';
}

function beginProviderPreset(kind,anchor){
  if(!Object.hasOwn(providerPresetDefinitions,kind)||!providerData.configured||settingsBusy)return;
  const preset=providerPresetDefinitions[kind];
  // 国内站/国外站只差 base_url：先让用户选站，再生成草稿，避免同一个供应商出现两份重复配置。
  if(Array.isArray(preset.sites)&&preset.sites.length){
    const where=anchor||document.querySelector('[data-do="add-provider"]');
    menu(where,'<div class="provider-preset-menu"><div class="preset-caption">'+t('选择站点')+' · '+escapeHTML(preset.name)+'</div>'+
      preset.sites.map(site=>button('choose-preset-site','<span>'+t(site.label)+'</span><small>'+escapeHTML(new URL(site.base_url).host)+'</small>',kind+':'+site.id,'preset-option')).join('')+'</div>');
    return;
  }
  startProviderPresetDraft(kind,null);
}

function randomUUID(){
  const c=typeof globalThis!=='undefined'?globalThis.crypto:null;
  if(c&&typeof c.randomUUID==='function'){
    try{const value=c.randomUUID();if(typeof value==='string'&&value)return value;}catch{}
  }
  if(c&&typeof c.getRandomValues==='function'){
    try{
      const bytes=new Uint8Array(16);
      c.getRandomValues(bytes);
      bytes[6]=(bytes[6]&0x0f)|0x40;
      bytes[8]=(bytes[8]&0x3f)|0x80;
      const hex=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
      if(/^[0-9a-f]{32}$/.test(hex))return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);
    }catch{}
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g,ch=>{
    const r=Math.random()*16|0;
    return (ch==='x'?r:(r&0x3)|0x8).toString(16);
  });
}

function startProviderPresetDraft(kind,siteId){
  const preset=providerPresetDefinitions[kind];
  if(!preset)return;
  stashProviderForm();
  const site=(preset.sites||[]).find(item=>item.id===siteId)||null;
  // 先复用已有供应商（内置默认项 / 同站点 / 同预设身份），再到没有匹配时新建 provider-<uuid>；
  // 否则用户每次点预设都会多出一份同名供应商（曾出现 Key 副本与无 Key 默认项并存）。
  const existing=findExistingProviderForPreset(kind,site);
  closeMenu();
  if(existing){
    selectSettingsProvider(existing.id);
    if(settingsDraft){
      // 保留原 id / api_key_configured / 名称 / 已配置模型，只让用户补充或更新 Key；
      // 保存走 PUT /api/providers/<原 id>，不产生重复供应商。
      settingsDraft.preset=settingsDraft.preset||kind;
      renderSettings();
      const form=$('providerForm');
      const field=form&&form.elements?form.elements.key:null;
      if(field&&typeof field.focus==='function')field.focus();
      return;
    }
  }
  const id='provider-'+randomUUID();
  settingsSelectedProviderId=id;
  settingsDraft={id,preset:kind,name:preset.name,base_url:site?site.base_url:preset.base_url,protocol:preset.protocol||'openai-chat',enabled:true,
    models:preset.models.map(model=>({id:model,name:model,economy_context:false,...presetModelCapability(kind,model)}))};
  closeMenu();renderSettings();
  const form=$('providerForm');
  const field=form&&form.elements?(kind==='custom'?form.elements.name:form.elements.key):null;
  if(field&&typeof field.focus==='function')field.focus();
}

// 预设草稿去重：按「内置 id → 同 base_url/站点 → 预设身份（域名/协议/preset 字段）」找已有供应商。
// 找不到返回 null，调用方仍创建 provider-<uuid>（自定义供应商不参与去重）。
function providerPresetBaseUrl(provider){
  return String(provider?.base_url||provider?.url||'').trim().replace(/\/+$/,'').toLowerCase();
}

function providerMatchesPresetIdentity(kind,provider){
  if(!provider||!kind||kind==='custom')return false;
  const id=String(provider.id||''),preset=String(provider.preset||'');
  const url=providerPresetBaseUrl(provider);
  if(kind==='deepseek')return id==='deepseek'||preset==='deepseek'||url==='https://api.deepseek.com'||(typeof providerHostname==='function'&&providerHostname(url)==='api.deepseek.com');
  if(kind==='opencode-go')return id==='opencode-go'||id==='opencode'||preset==='opencode-go'||(typeof isGoProvider==='function'&&isGoProvider(provider));
  if(kind==='glm')return preset==='glm'||(typeof isGlmProvider==='function'&&isGlmProvider(provider));
  if(kind==='minimax-mplan')return preset==='minimax-mplan'||(typeof isMiniMaxProvider==='function'&&isMiniMaxProvider(provider)&&url.includes('/anthropic'));
  if(kind==='minimax')return preset==='minimax'||(typeof isMiniMaxProvider==='function'&&isMiniMaxProvider(provider)&&!url.includes('/anthropic'));
  return false;
}

function findExistingProviderForPreset(kind,site){
  const preset=providerPresetDefinitions[kind];
  const list=Array.isArray(providerData?.configured)?providerData.configured:[];
  if(!preset||!list.length)return null;
  // 1) 预设 id 与已有供应商 id 完全相同：内置 deepseek / opencode-go 默认项直接编辑原 id。
  const byId=list.find(provider=>provider&&provider.id===kind);
  if(byId)return byId;
  // 2) 同 base_url / 同站点视为同一供应商（GLM、MiniMax 的国内站/国外站各算一份）。
  const target=providerPresetBaseUrl({base_url:site?site.base_url:preset.base_url});
  if(target){
    const sameSite=list.filter(provider=>provider&&providerPresetBaseUrl(provider)===target);
    if(sameSite.length)return sameSite.find(provider=>provider.api_key_configured===true)||sameSite[0];
  }
  // 3) 历史副本（provider-<uuid>）按域名/协议/preset 身份认回预设，优先带 Key 的那份。
  const sameIdentity=list.filter(provider=>providerMatchesPresetIdentity(kind,provider));
  return sameIdentity.find(provider=>provider.api_key_configured===true)||sameIdentity[0]||null;
}

function selectSettingsProvider(id){
  const provider=providerData.configured?.find(p=>p.id===id);
  const stateCache=typeof providerDraftStates!=='undefined'?providerDraftStates:null;
  const saved=stateCache?stateCache.get(id):null;
  if(!provider&&!saved){settingsSelectedProviderId=null;settingsDraft=null;return;}
  settingsSelectedProviderId=provider?provider.id:(saved.id||id);
  const memo=providerDraftCache.get(id)||{};
  if(saved){
    let draft;
    try{draft=JSON.parse(JSON.stringify(saved));}catch(_){draft={...saved};}
    draft.id=provider?provider.id:(saved.id||id);
    draft.name=memo.name??draft.name;
    draft.base_url=memo.base_url??draft.base_url;
    draft.protocol=memo.protocol??draft.protocol;
    if(provider){
      draft.enabled=provider.enabled!==false;
      draft.api_key_configured=provider.api_key_configured===true;
    }
    draft.models=Array.isArray(draft.models)?draft.models.map(m=>({...m,efforts:modelNativeEffortLevels(m)})):[];
    settingsDraft=draft;
    return;
  }
  settingsDraft={
    id:provider.id,name:memo.name??provider.name,base_url:memo.base_url??provider.base_url,protocol:memo.protocol??provider.protocol,
    enabled:provider.enabled!==false,api_key_configured:provider.api_key_configured===true,
    models:provider.models.map(m=>({...m,efforts:modelNativeEffortLevels(m)}))
  };
}

function modelNativeEffortLevels(config){
  const source=Array.isArray(config?.native_efforts)&&config.native_efforts.length
    ?config.native_efforts
    :(Array.isArray(config?.efforts)?config.efforts:[]);
  return [...new Set(source.filter(level=>typeof level==='string'&&level.trim()))];
}

function stashProviderForm() {
  const form=$('providerForm');
  if(!form||!settingsDraft)return;
  if(form.dataset.providerId!==String(settingsDraft.id))return;
  for(const name of ['name','base_url','protocol'])settingsDraft[name]=form.elements[name].value;
  providerDraftCache.set(settingsDraft.id,{name:settingsDraft.name,base_url:settingsDraft.base_url,protocol:settingsDraft.protocol});
  if(typeof providerDraftStates!=='undefined'){
    let snapshot;
    try{snapshot=JSON.parse(JSON.stringify(settingsDraft));}catch(_){snapshot={...settingsDraft};}
    providerDraftStates.set(settingsDraft.id,snapshot);
  }
}

function formatContextWindow(value) {
  const v=Number(value);
  if(!Number.isFinite(v)||v<=0)return '';
  // 1,048,576 这类 1MiB 上限在界面上按供应商口径显示为 1M，不显示 1.0M。
  if(v>=1_000_000){const m=v/1_000_000;return (Number.isInteger(m)?m.toFixed(0):m.toFixed(1).replace(/\.0$/,''))+'M';}
  if(v>=1_000)return Math.round(v/1_000)+'K';
  return String(v);
}

function tokenUsageText() {
  if(tokenUsage.state==='loading')return t('正在读取…');
  if(tokenUsage.state!=='ready')return t('不可用');
  if(!tokenUsage.counted_steps)return t('暂无可统计记录');
  return tokenUsage.total_tokens.toLocaleString('zh-CN')+' Tokens';
}

async function refreshTokenUsage() {
  tokenUsage={state:'loading'};
  try{
    const result=await providerApi('/api/settings/token-usage');
    const {total_tokens,counted_steps}=result.data||{};
    if(!result.ok||![total_tokens,counted_steps].every(n=>Number.isSafeInteger(n)&&n>=0)||(!counted_steps&&total_tokens)){
      tokenUsage={state:'unavailable'};
    }else tokenUsage={state:'ready',total_tokens,counted_steps};
  }catch{tokenUsage={state:'unavailable'};}
  if($('settingsTokenUsage'))$('settingsTokenUsage').textContent=tokenUsageText();
}

const cachePrewarm={enabled:null,loading:false,error:false};
let cachePrewarmInFlight=null;
function loadCachePrewarm(force=false){
  if(cachePrewarmInFlight)return cachePrewarmInFlight;
  if(!force&&(cachePrewarm.loading||cachePrewarm.enabled!==null||cachePrewarm.error))return Promise.resolve(false);
  cachePrewarm.loading=true;cachePrewarm.error=false;
  cachePrewarmInFlight=providerApi('/api/cache-prewarm').then(result=>{
    if(result&&result.ok&&result.data&&typeof result.data.enabled==='boolean'){cachePrewarm.enabled=result.data.enabled===true;return true;}
    cachePrewarm.error=true;return false;
  }).catch(()=>{cachePrewarm.error=true;return false;}).finally(()=>{cachePrewarm.loading=false;cachePrewarmInFlight=null;});
  return cachePrewarmInFlight;
}
async function loadAndRenderCachePrewarm(force=false){
  if(cachePrewarm.loading||cachePrewarmInFlight||(!force&&(cachePrewarm.enabled!==null||cachePrewarm.error)))return;
  await loadCachePrewarm(force);
  if(!$('settingsPage').hidden&&settingsTab==='模型')renderSettings();
}
async function toggleCachePrewarm(){
  if(cachePrewarm.enabled===null||cachePrewarm.loading)return;
  const next=!cachePrewarm.enabled;
  try{
    const result=await providerApi('/api/settings/basic',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({cache_prewarm:next})});
    if(!result.ok)throw new Error('HTTP '+result.status);
    cachePrewarm.enabled=next;
    toast(next?t('已开启全局缓存预热'):t('已关闭全局缓存预热'));
    renderSettings();
  }catch(error){toast(t('保存失败：{detail}',{detail:error.message}));}
}
function cachePrewarmMarkup(){
  if(cachePrewarm.enabled===null&&!cachePrewarm.loading&&!cachePrewarm.error)loadAndRenderCachePrewarm();
  const on=cachePrewarm.enabled===true,unavailable=cachePrewarm.enabled===null;
  const error=cachePrewarm.error?'<small class="quiet cache-prewarm-error" role="status">'+t('无法读取缓存预热状态。')+'</small>':'';
  return '<section class="cache-prewarm-card" aria-labelledby="cachePrewarmTitle"><div class="cache-prewarm-copy"><strong id="cachePrewarmTitle">'+t('全局缓存预热')+'</strong><small>'+t('部分供应商会很快丢弃 KV 缓存；开启后每 5 分钟发送一个很小的 OK 请求，让最近用过的对话缓存保持活跃；会消耗少量 token。')+'</small>'+error+'</div><button type="button" role="switch" aria-checked="'+(on?'true':'false')+'" aria-labelledby="cachePrewarmTitle" class="cache-switch'+(on?' on':'')+'" data-do="toggle-cache-prewarm" '+(unavailable?'disabled':'')+'><span aria-hidden="true"></span></button>'+(cachePrewarm.error?button('retry-cache-prewarm',t('重新读取'),undefined,'secondary'):'')+'</section>';
}
function renderModelSettings(){
  const intro='<h3>'+t('供应商与模型')+'</h3>'+cachePrewarmMarkup()+'<button type="button" class="settings-usage usage-entry" data-do="open-usage" title="'+t('查看用量统计')+'"><span>'+t('共消耗 Tokens')+'</span><strong id="settingsTokenUsage" aria-live="polite">'+tokenUsageText()+'</strong><small>'+t('仅统计本地保留、具备用量数据的模型步骤；不含模拟运行，也不是供应商额度。')+'</small></button>';
  if(providerData.request||providerData.mode==='loading')return intro+'<p class="quiet" role="status">'+t('正在读取后端配置…')+'</p>';
  if(providerData.mode==='preview')return intro+'<p class="quiet">'+t('静态预览不连接供应商，也不会接收或保存 API Key。')+'</p>';
  if(!providerData.configured)return intro+'<p class="quiet" role="status">'+t('无法读取后端供应商配置。')+'</p>'+button('settings-retry-providers',t('重新读取'),undefined,'secondary');
  if(!settingsSelectedProviderId)selectSettingsProvider(providerData.configured[0]?.id);
  const draft=settingsDraft;
  const rows=providerData.configured.map(p=>({id:p.id,name:p.name,base_url:p.base_url,enabled:p.enabled}));
  if(typeof providerDraftStates!=='undefined')providerDraftStates.forEach((saved,id)=>{
    if(!saved||rows.some(p=>p.id===id))return;
    rows.push({id,name:saved.name||t('新供应商'),base_url:saved.base_url,preset:saved.preset,enabled:saved.enabled!==false});
  });
  if(draft&&!rows.some(p=>p.id===draft.id))rows.push({...draft,name:draft.name||t('新供应商')});
  const isRouter=providerData.mode==='router';
  const status=isRouter?t('当前后端使用此处的供应商配置。保存并不验证供应商连通性；部分运行设置可能需重启后端。'):
    t('当前使用{mode}模式。此处保存的供应商及 Key 仅在以 router 模式启动时参与路由，不会更改当前运行配置。',{mode:providerModes[providerData.mode]});
  return intro+'<p class="quiet settings-intro">'+status+'</p><div class="provider-workspace"><aside class="provider-sidebar"><div class="provider-list-heading">'+t('供应商')+'</div>'+
    rows.map(p=>'<div class="provider-list-row '+(p.id===settingsSelectedProviderId?'active':'')+'">'+button('settings-provider',providerMark(p,true)+'<span class="provider-list-name">'+escapeHTML(p.name)+'</span>'+(p.enabled===false?'<small>'+t('已关闭')+'</small>':''),escapeHTML(p.id),'provider-switch')+
    (providerData.configured.some(saved=>saved.id===p.id)?button('provider-row-menu',icon('more'),escapeHTML(p.id),'provider-more'):'')+'</div>').join('')+
    button('add-provider',icon('plus')+t('添加供应商'),undefined,'provider-add')+'</aside><div class="provider-editor">'+(draft?providerFormMarkup(draft):'<p class="quiet">'+t('尚未配置供应商。')+'</p>')+'</div></div>';
}

function protocolOptions(selected,inherit=false){
  return (inherit?'<option value="">'+t('继承供应商协议')+'</option>':'')+Object.entries(settingsProtocols).map(([id,label])=>
    '<option value="'+id+'" '+(id===selected?'selected':'')+'>'+label+'</option>').join('');
}

function providerFormMarkup(p){
  const preset=p.preset||(isGoProvider(p)?'opencode-go':isGlmProvider(p)?'glm':isMiniMaxProvider(p)?(String(p.base_url||p.url||'').includes('/anthropic')?'minimax-mplan':'minimax'):p.id==='deepseek'||providerHostname(p.base_url)==='api.deepseek.com'?'deepseek':null);
  const keyUrl=providerPresetDefinitions[preset]?.keyUrl;
  const exists=providerData.configured.some(provider=>provider.id===p.id);
  return '<form id="providerForm" data-provider-id="'+escapeHTML(p.id)+'" autocomplete="off" method="post"><div class="field-pair"><label class="field">'+t('供应商名称')+'<input name="name" required value="'+escapeHTML(p.name)+'"></label><label class="field">'+t('默认协议')+'<select name="protocol">'+protocolOptions(p.protocol)+'</select></label></div>'+
    '<label class="field">Base URL<input name="base_url" type="url" required value="'+escapeHTML(p.base_url)+'" placeholder="https://api.example.com"></label>'+
    '<div class="field"><label for="providerKey">API Key</label><div class="secret-row"><input id="providerKey" type="password" name="key" autocomplete="new-password" spellcheck="false" placeholder="'+(exists?t('留空保留后端现有 Key'):t('输入 API Key'))+'">'+
    '<button type="button" class="icon-btn" data-do="show-key" aria-label="'+t('显示输入的 API Key')+'" aria-pressed="false">'+icon('eye')+'</button></div>'+
    '<div class="provider-key-actions">'+(p.api_key_configured?button('settings-reveal-key',t('查看已保存 Key'),undefined,'text-btn'):'')+
    (keyUrl?'<a href="'+keyUrl+'" target="_blank" rel="noopener noreferrer">'+t('前往供应商获取 API Key ↗')+'</a>':'')+'</div></div>'+
    '<div class="panel-title">'+t('模型 · {count}',{count:p.models.length})+'</div>'+p.models.map((m,i)=>modelRowMarkup(m,i)).join('')+
    (p.models.some(m=>isDeepSeek1214Model(p,m.id))?'<p class="model-release-note">'+t(deepSeek1214Note(p))+'</p>':'')+
    button('add-model',icon('plus')+t('添加模型'),undefined,'text-btn')+'<div class="actions">'+button('close-settings',t('取消'),undefined,'secondary')+'<button type="submit" class="primary" '+(settingsBusy?'disabled':'')+'>'+t('保存')+'</button></div></form>';
}

function renderSettings() {
  if(onboardingStep==='provider'&&setupProviderEditing){renderSetupProvider();return;}
  stashProviderForm();
  const renderers={基础:renderBasicSettings,快捷指令:renderQuickCommandSettings,模型:renderModelSettings,Agents:renderAgentSettings,关于:renderAboutSettings};
  if(settingsTab==='模型'&&!$('settingsTokenUsage'))refreshTokenUsage();
  mountSettingsPage('<div class="settings-layout"><nav class="settings-nav" aria-label="'+t('设置分类')+'">'+Object.keys(renderers).map(tab=>button('settings-tab',t(tab),tab,tab===settingsTab?'selected':'')).join('')+'</nav><div class="settings-content">'+renderers[settingsTab]()+'</div></div>');
  if(settingsTab==='关于')refreshUpdateStateLine();
  if(providerData.request)providerData.request.then(()=>{
    if(!$('settingsPage').hidden&&settingsTab==='模型')renderSettings();
  });
}
function mountSettingsPage(content) {
  closeMenu();
  if($('dialog').open)closeDialog();
  $('dialogBody').innerHTML='';
  if($('settingsPage').hidden)settingsReturnFocus=document.activeElement;
  $('app').hidden=true;
  if(onboardingStep==='provider')$('onboarding').hidden=true;
  $('settingsPage').hidden=false;
  const previousKey=$('providerKey'),previousProvider=$('providerForm')?.dataset.providerId;
  $('settingsPageBody').innerHTML=content;
  if(previousKey){
    if(previousProvider===$('providerForm')?.dataset.providerId&&$('providerKey')){
      previousKey.type='password';
      if(typeof $('providerKey').replaceWith==='function')$('providerKey').replaceWith(previousKey);
    }else previousKey.value='';
  }
  if(typeof window.BudianRouter?.push==='function'){
    if(window.BudianRouter.current().page!=='settings')window.BudianRouter.push('#settings');
  }else if(location.hash!=='#settings')history.pushState({page:'settings',returnHash:location.hash},'','#settings');
  $('settingsPage').scrollTop=0;
}
function closeSettingsPage(options) {
  // 清除 DOM 前同步冲洗当前指令草稿：焦点离开 textarea 的 change 可能来不及触发。
  try { flushBasicInstruction({keepalive:true}); } catch (_) { /* 保存失败由保存链提示 */ }
  if(typeof hideUsagePage==='function')hideUsagePage();
  closeMenu();
  if($('dialog').open)closeDialog();
  $('settingsPage').hidden=true;
  const key=$('providerKey');
  if(key)key.value='';
  $('settingsPageBody').innerHTML='';
  $('app').hidden=false;
  if(onboardingStep==='provider')$('onboarding').hidden=false;
  settingsDraft=null;
  settingsSelectedProviderId=null;
  providerDraftCache.clear();
  if(typeof providerDraftStates!=='undefined')providerDraftStates.clear();
  if(!(options&&options.fromRoute)){
    const router=window.BudianRouter;
    const route=router?router.current():null;
    const onSettings=route?route.page==='settings':location.hash==='#settings';
    if(onSettings){
      const historyState=router?router.state():(typeof history!=='undefined'&&history?history.state:null);
      let returnHash=(historyState&&typeof historyState.returnHash==='string')?historyState.returnHash:'';
      if(returnHash==='#settings'||returnHash==='#usage')returnHash='';
      if(router&&historyState&&historyState.page==='settings'&&historyState.fromApp===true){
        router.back();
      }else if(router){
        router.replace(returnHash);
      }else if(location.hash==='#settings'){
        const state=returnHash.startsWith('#session/')?{page:'session'}:{page:'home'};
        history.replaceState(state,'',location.pathname+location.search+returnHash);
      }
    }
  }
  renderStrip();
  settingsReturnFocus?.focus?.();
}
function selectedThemePreference(){
  try{const value=localStorage.getItem('budian-theme');return ['light','dark','system'].includes(value)?value:'system';}catch{return 'system';}
}
function applyThemePreference(value){
  const resolved=value==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):value;
  document.documentElement.dataset.theme=resolved;
  try{localStorage.setItem('budian-theme',value);}catch{}
}
function themePreview(kind,label,active){
  return '<button type="button" class="theme-choice '+(active?'selected':'')+'" data-do="choose-theme" data-value="'+kind+'" aria-pressed="'+active+'"><span class="theme-thumbnail theme-'+kind+'"><span class="theme-mini-nav"><i></i><i></i><i></i></span><span class="theme-mini-main"><span class="theme-mini-title"></span><span class="theme-mini-composer"><i></i></span></span></span><span class="theme-choice-label">'+label+(active?icon('check'):'')+'</span></button>';
}
const XIAOLAN_STORE_KEY='budian.xiaolanPet.v1';
let xiaolanDialogOpen=false;
function xiaolanReduceEffective(settings){
  if(settings.reduceMotion!==null)return !!settings.reduceMotion;
  try{return typeof matchMedia==='function'&&matchMedia('(prefers-reduced-motion: reduce)').matches;}catch(_){return false;}
}
function xiaolanSettingsState(){
  try{
    const host=window.xiaolanPetHost;
    if(host&&typeof host.getSettings==='function')return host.getSettings();
    const prefs=window.BudianClientStore&&window.BudianClientStore.preferences;
    const raw=(prefs&&typeof prefs.readJson==='function'?prefs.readJson(XIAOLAN_STORE_KEY,null):JSON.parse(localStorage.getItem(XIAOLAN_STORE_KEY)||'null'))||{};
    const sleep=Number(raw.sleepAfter);
    return {
      enabled:raw.enabled===true,
      size:[48,52,56,60,64,68,72].includes(Number(raw.size))?Number(raw.size):48,
      bubble:raw.bubble!==false,
      reduceMotion:raw.reduceMotion===null||raw.reduceMotion===undefined?null:!!raw.reduceMotion,
      sleepAfter:[0,60000,180000,300000].includes(sleep)?sleep:180000
    };
  }catch(_){
    return {enabled:false,size:48,bubble:true,reduceMotion:null,sleepAfter:180000};
  }
}
function xiaolanAppearanceMarkup(){
  const settings=xiaolanSettingsState();
  const on=settings.enabled;
  const note=t('显示小蓝；桌面版为原生桌宠，网页版在页面内显示并可拖动位置；关闭后隐藏。');
  return '<div class="basic-section xiaolan-appearance"><div class="basic-label">'+t('外观')+'</div>'+
    '<div class="xiaolan-row"><div class="xiaolan-copy"><strong id="xiaolanPetLabel">'+t('小蓝桌宠')+'</strong>'+
    '<small class="settings-note" id="xiaolanPetNote">'+note+'</small></div>'+
    '<div class="xiaolan-actions">'+
    '<button type="button" id="xiaolanEnabled" class="xiaolan-switch'+(on?' on':'')+'" role="switch" aria-checked="'+(on?'true':'false')+'" aria-labelledby="xiaolanPetLabel" data-do="toggle-xiaolan"><span aria-hidden="true"></span></button>'+
    button('xiaolan-settings',t('设置'),undefined,'secondary')+
    '</div></div></div>';
}
function xiaolanSyncBasic(settings){
  const sw=$('xiaolanEnabled');
  if(!sw)return;
  const on=settings.enabled;
  sw.setAttribute('aria-checked',on?'true':'false');
  sw.classList.toggle('on',on);
}
function xiaolanSyncDialog(settings){
  const sizeInput=$('xiaolanSize');
  if(sizeInput)sizeInput.value=String(settings.size);
  const sizeOut=$('xiaolanSizeOut');
  if(sizeOut)sizeOut.textContent=String(settings.size);
  const bubble=$('xiaolanBubble');
  if(bubble){bubble.setAttribute('aria-checked',settings.bubble?'true':'false');bubble.classList.toggle('on',settings.bubble);}
  const reduceOn=xiaolanReduceEffective(settings);
  const reduce=$('xiaolanReduce');
  if(reduce){reduce.setAttribute('aria-checked',reduceOn?'true':'false');reduce.classList.toggle('on',reduceOn);}
  const reduceNote=$('xiaolanReduceNote');
  if(reduceNote)reduceNote.textContent=settings.reduceMotion===null?t('默认跟随系统；手动调整后以你的选择为准。'):t('已手动设置；可点“跟随系统”恢复。');
  const sleep=$('xiaolanSleepAfter');
  if(sleep)sleep.value=String(settings.sleepAfter);
}
function xiaolanSyncAll(settings){xiaolanSyncBasic(settings);xiaolanSyncDialog(settings);}
function xiaolanApplySettings(patch){
  let state;
  const host=window.xiaolanPetHost;
  if(host&&typeof host.setSettings==='function')state=host.setSettings(patch);
  else{
    const next=Object.assign(xiaolanSettingsState(),patch);
    const prefs=window.BudianClientStore&&window.BudianClientStore.preferences;
    if(prefs&&typeof prefs.writeJson==='function')prefs.writeJson(XIAOLAN_STORE_KEY,next);
    else try{localStorage.setItem(XIAOLAN_STORE_KEY,JSON.stringify(next));}catch(_){}
    state=next;
  }
  xiaolanSyncAll(state);
  return state;
}
function bindXiaolanDialog(){
  const dlg=$('dialog');
  if(!dlg||dlg.dataset.xiaolanBound)return;
  dlg.dataset.xiaolanBound='1';
  dlg.addEventListener('close',()=>{
    if(!xiaolanDialogOpen)return;
    xiaolanDialogOpen=false;
    const page=$('settingsPage');
    const trigger=page&&!page.hidden?document.querySelector('#settingsPage [data-do="xiaolan-settings"]'):null;
    if(trigger&&typeof trigger.focus==='function')trigger.focus();
  });
  dlg.addEventListener('click',(event)=>{
    if(event.target===dlg)closeDialog();
  });
}
function openXiaolanSettingsDialog(){
  const settings=xiaolanSettingsState();
  const reduceOn=xiaolanReduceEffective(settings);
  const sleepLabel=(value)=>value===0?((typeof budianLang==='function'&&budianLang()==='en')?'Off':'关闭'):t(value===60000?'1 分钟':value===180000?'3 分钟':'5 分钟');
  const sleepOptions=[[0,sleepLabel(0)],[60000,sleepLabel(60000)],[180000,sleepLabel(180000)],[300000,sleepLabel(300000)]];
  const content='<div class="dialog-content xiaolan-settings-form">'+
    '<div class="xiaolan-field"><div class="xiaolan-field-head"><label for="xiaolanSize">'+t('大小')+'</label><output id="xiaolanSizeOut" for="xiaolanSize">'+settings.size+'</output></div>'+
    '<input id="xiaolanSize" type="range" min="48" max="72" step="4" value="'+settings.size+'" aria-label="'+t('大小')+'"></div>'+
    '<div class="xiaolan-field-row"><div><strong id="xiaolanBubbleLabel">'+t('气泡')+'</strong><small class="settings-note">'+t('桌宠说话时显示文字气泡。')+'</small></div>'+
    '<button type="button" id="xiaolanBubble" class="xiaolan-switch'+(settings.bubble?' on':'')+'" role="switch" aria-checked="'+(settings.bubble?'true':'false')+'" aria-labelledby="xiaolanBubbleLabel" data-do="toggle-xiaolan-bubble"><span aria-hidden="true"></span></button></div>'+
    '<div class="xiaolan-field-row"><div><strong id="xiaolanReduceLabel">'+t('减少动态')+'</strong><small class="settings-note" id="xiaolanReduceNote">'+(settings.reduceMotion===null?t('默认跟随系统；手动调整后以你的选择为准。'):t('已手动设置；可点“跟随系统”恢复。'))+'</small></div>'+
    '<div class="xiaolan-actions">'+
    '<button type="button" id="xiaolanReduce" class="xiaolan-switch'+(reduceOn?' on':'')+'" role="switch" aria-checked="'+(reduceOn?'true':'false')+'" aria-labelledby="xiaolanReduceLabel" data-do="toggle-xiaolan-reduce"><span aria-hidden="true"></span></button>'+
    button('xiaolan-reduce-system',t('跟随系统'),undefined,'text-btn')+'</div></div>'+
    '<div class="xiaolan-field"><label for="xiaolanSleepAfter">'+t('自动休息')+'</label>'+
    '<select id="xiaolanSleepAfter">'+sleepOptions.map(([value,label])=>'<option value="'+value+'"'+(value===settings.sleepAfter?' selected':'')+'>'+label+'</option>').join('')+'</select></div>'+
    '<p class="settings-note">'+t('恢复默认值只重置大小、气泡、动态与自动休息，不会改变桌宠开关。')+'</p>'+
    '<div class="actions xiaolan-dialog-actions">'+
    '<button type="button" class="secondary" id="xiaolanResetPos" data-do="xiaolan-reset-position">'+t('重置位置')+'</button>'+
    '<button type="button" class="secondary" data-do="xiaolan-reset-defaults">'+t('恢复默认值')+'</button>'+
    '<button type="button" class="primary" data-do="close-dialog">'+t('完成')+'</button>'+
    '</div></div>';
  bindXiaolanDialog();
  dialog(t('小蓝桌宠设置'),content);
  xiaolanDialogOpen=true;
  const target=$('xiaolanSize')||(document.querySelector('#dialog button'));
  window.setTimeout(()=>{try{target&&target.focus();}catch(_){}},0);
}
function renderBasicSettings(){
  const chosen=selectedThemePreference();
  return '<h3>'+t('基础设置')+'</h3><div class="basic-section"><div class="basic-label">'+t('界面语言')+'</div>'+button('language-menu','<span>'+escapeHTML(basicSettings.language)+'</span>'+icon('down'),undefined,'language-trigger')+'<small class="settings-note">'+t('切换语言后会刷新页面，全部界面文案随之切换。')+'</small></div><div class="basic-section"><div class="basic-label">'+t('主题')+'</div><div class="theme-choices" role="group" aria-label="'+t('选择主题')+'">'+[['system',t('跟随系统')],['light',t('浅色')],['dark',t('深色')]].map(([value,label])=>themePreview(value,label,value===chosen)).join('')+'</div></div>'+xiaolanAppearanceMarkup()+'<label class="field">'+t('自定义指令')+'<textarea id="instruction" rows="4" aria-describedby="instructionNote" placeholder="'+t('记录你的工作偏好…')+'">'+escapeHTML(basicSettings.instruction)+'</textarea><small id="instructionNote" class="settings-note">'+t('离开输入框后自动保存到本机，并注入系统提示。')+'</small></label>'+button('onboarding',t('重新查看首次引导'),undefined,'secondary')+'<p class="quiet settings-version">'+releaseVersionText()+'</p>';
}
function quickCommandListForSettings(){
  return Array.isArray(basicSettings.quick_commands)?basicSettings.quick_commands:[];
}
function quickCommandPromptForDisplay(command){
  if(typeof quickCommandPromptText==='function')return quickCommandPromptText(command);
  const prompt=command&&typeof command.prompt==='string'?command.prompt:'';
  const promptEn=command&&typeof command.prompt_en==='string'?command.prompt_en:'';
  const useEnglish=typeof budianLang==='function'&&budianLang()==='en';
  return useEnglish&&promptEn.trim()?promptEn:prompt;
}
function renderQuickCommandSettings(){
  const commands=quickCommandListForSettings();
  const disabled=quickCommandsBusy?' disabled':'';
  const rows=commands.map((command,index)=>{
    const id=String(command.id||index);
    const trigger=String(command.trigger||'');
    const enabled=command.enabled!==false;
    const label=t(enabled?'关闭快捷指令 {trigger}':'启用快捷指令 {trigger}',{trigger});
    return '<div class="quick-command-row'+(enabled?'':' is-off')+'" data-quick-command="'+escapeHTML(id)+'">'+
      '<div class="quick-command-head"><code class="quick-command-trigger">#'+escapeHTML(trigger)+'</code>'+
      (command.preset?'<span class="quick-command-badge">'+t('预设')+'</span>':'')+
      '<button type="button" class="quick-command-toggle'+(enabled?' on':'')+'" role="switch" aria-checked="'+(enabled?'true':'false')+'" aria-label="'+escapeHTML(label)+'" data-do="toggle-quick-command" data-value="'+escapeHTML(id)+'"'+disabled+'><span aria-hidden="true"></span><span class="quick-command-state">'+t(enabled?'已启用':'已关闭')+'</span></button>'+
      button('delete-quick-command',t('删除'),id,'text-btn',t('删除快捷指令 {trigger}',{trigger}))+
      '</div>'+
      '<p class="quick-command-prompt">'+escapeHTML(quickCommandPromptForDisplay(command))+'</p>'+
      '</div>';
  }).join('');
  return '<h3>'+t('快捷指令')+'</h3>'+
    '<p class="quiet settings-intro">'+t('在输入框输入 # 弹出快捷指令列表，选择后把整段提示词加入输入框。预设可单独启用或关闭。')+'</p>'+
    '<div class="quick-command-list">'+(rows||'<p class="quiet quick-command-empty">'+t('还没有快捷指令，添加一个吧。')+'</p>')+'</div>'+
    '<form id="quickCommandForm" class="quick-command-add" autocomplete="off">'+
      '<div class="quick-command-add-title">'+t('添加快捷指令')+'</div>'+
      '<label class="field">'+t('触发词')+'<input id="quickCommandTrigger" name="trigger" required maxlength="32" placeholder="'+t('例如 review')+'" autocomplete="off" spellcheck="false"></label>'+
      '<label class="field">'+t('提示词')+'<textarea id="quickCommandPrompt" name="prompt" rows="3" required maxlength="8000" placeholder="'+t('选择后加入输入框的完整提示词')+'"></textarea></label>'+
      '<div class="quick-command-add-actions"><button type="submit" class="secondary"'+disabled+'>'+t('添加快捷指令')+'</button></div>'+
    '</form>';
}
function validateNewQuickCommand(trigger,prompt){
  const cleanTrigger=String(trigger||'').trim().replace(/^#+/,'').trim();
  const cleanPrompt=String(prompt||'').trim();
  if(!cleanTrigger||!cleanPrompt)return {error:'请填写触发词和提示词'};
  if(cleanTrigger.length>32||/[\s#]/.test(cleanTrigger))return {error:'触发词只能包含不含空格和 # 的连续字符'};
  if(cleanPrompt.length>8000)return {error:'提示词不能超过 8000 字'};
  const duplicated=quickCommandListForSettings().some(command=>String(command.trigger||'').toLowerCase()===cleanTrigger.toLowerCase());
  if(duplicated)return {error:'此触发词已存在'};
  return {trigger:cleanTrigger,prompt:cleanPrompt};
}
async function saveQuickCommands(next,successMessage,options){
  if(quickCommandsBusy)return false;
  const previous=quickCommandListForSettings();
  const clearForm=Boolean(options&&options.clearForm);
  const draftTrigger=$('quickCommandTrigger')?.value||'';
  const draftPrompt=$('quickCommandPrompt')?.value||'';
  let saved=false;
  quickCommandsBusy=true;
  basicSettings.quick_commands=next;
  try{
    const result=await providerApi('/api/settings/basic',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({quick_commands:next})});
    if(!result.ok)throw new Error('HTTP '+(result.status||'?'));
    basicSettings.quick_commands=Array.isArray(result.data&&result.data.quick_commands)?result.data.quick_commands:next;
    if(clearForm){
      const triggerField=$('quickCommandTrigger');if(triggerField)triggerField.value='';
      const promptField=$('quickCommandPrompt');if(promptField)promptField.value='';
    }
    saved=true;
    toast(t(successMessage||'快捷指令已保存'));
    return true;
  }catch(_){
    basicSettings.quick_commands=previous;
    toast(t('快捷指令保存失败'));
    return false;
  }finally{
    quickCommandsBusy=false;
    if(!$('settingsPage').hidden&&settingsTab==='快捷指令')renderSettings();
    if(!(saved&&clearForm)&&(draftTrigger||draftPrompt)){
      const triggerField=$('quickCommandTrigger');if(triggerField)triggerField.value=draftTrigger;
      const promptField=$('quickCommandPrompt');if(promptField)promptField.value=draftPrompt;
    }
  }
}
function addQuickCommandFromInputs(trigger,prompt){
  if(quickCommandsBusy)return Promise.resolve(false);
  const checked=validateNewQuickCommand(trigger,prompt);
  if(checked.error){toast(t(checked.error));return Promise.resolve(false);}
  const id='quick-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,8);
  const next=[...quickCommandListForSettings(),{id,trigger:checked.trigger,prompt:checked.prompt,prompt_en:'',enabled:true,preset:false}];
  return saveQuickCommands(next,'快捷指令已添加',{clearForm:true});
}
function toggleQuickCommand(id){
  if(quickCommandsBusy)return Promise.resolve(false);
  const current=quickCommandListForSettings();
  const index=current.findIndex(command=>String(command.id)===String(id));
  if(index<0)return Promise.resolve(false);
  const next=current.map((command,i)=>i===index?{...command,enabled:command.enabled===false}:command);
  return saveQuickCommands(next,next[index].enabled?'快捷指令已启用':'快捷指令已关闭');
}
function deleteQuickCommand(id){
  if(quickCommandsBusy)return Promise.resolve(false);
  const current=quickCommandListForSettings();
  const index=current.findIndex(command=>String(command.id)===String(id));
  if(index<0)return Promise.resolve(false);
  return saveQuickCommands(current.filter((_,i)=>i!==index),'快捷指令已删除');
}
async function uploadSkillFile(input){
  const file=input.files&&input.files[0];
  if(!file)return;
  const form=new FormData();
  form.append('file',file,file.name||'SKILL.md');
  try{
    const res=await fetch('/api/skills',{method:'POST',body:form});
    const payload=await res.json().catch(()=>({}));
    if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
    toast(t('Skill 已安装：{name}',{name:(payload.skill&&payload.skill.name)||file.name}));
    refreshSkillList();
  }catch(error){toast(t('安装失败：{detail}',{detail:error.message}));}
  finally{input.value='';}
}
async function refreshSkillList(){
  try{
    const res=await fetch('/api/skills',{headers:{Accept:'application/json'}});
    const payload=await res.json().catch(()=>({}));
    const list=Array.isArray(payload.skills)?payload.skills:[];
    const host=document.getElementById('agentSkillsList');
    if(host)host.innerHTML=list.length?list.map(skill=>'<div class="agent-skill-row"><strong>'+escapeHTML(skill.name||'')+'</strong><small>'+escapeHTML(String(skill.description||'').slice(0,80))+'</small></div>').join(''):'<p class="quiet">'+t('尚未安装 Skill。')+'</p>';
  }catch{}
}
function renderAgentSettings(){
  setTimeout(refreshSkillList,0);
  return '<h3>Agents</h3><div class="agent-setting-group"><div class="agent-setting-row"><span><strong>Ultra Agents Team</strong><small>'+t('由后端管理，设置页不能开启或关闭协作。')+'</small></span></div><div class="agent-setting-row"><span><strong>'+t('子代理并发上限')+'</strong><small>'+t('后端默认每个主会话最多 8 个活动子代理，此处不可修改。')+'</small></span></div></div><section class="agent-skills-section" aria-labelledby="agentSkillsHeading"><div class="agent-skills-heading"><div><h4 id="agentSkillsHeading">Skills</h4><p>'+t('安装 SKILL.md 或 .zip；模型与用户都可使用已安装的 Skill。')+'</p></div><button type="button" class="secondary" data-do="install-skill">'+t('安装 Skill')+'</button></div><input id="skillFile" type="file" accept=".md,.zip" hidden><div id="agentSkillsList" class="agent-skill-list"><p class="quiet">'+t('正在读取已安装 Skill…')+'</p></div></section><div class="agent-info-heading">'+t('协作与运行环境')+'</div><div class="agent-info-list"><div><strong>'+t('子代理权限')+'</strong><p>'+t('由启动它的主代理按任务选择。')+'</p></div><div><strong>'+t('工作区')+'</strong><p>'+t('代理共享当前工作区，便于协作与交接。')+'</p></div><div><strong>'+t('系统环境')+'</strong><p>'+t('可用命令与既有 CLI 登录态取决于后端运行环境。')+'</p></div><div><strong>'+t('代理通信')+'</strong><p>'+t('运行中的代理可向主代理或其他代理发送消息。')+'</p></div></div>';
}
// The lookup runs in the user's browser, never on the possibly remote backend.
// Only the two hard-coded destinations are used; the service cannot supply a URL.
async function openAboutWebsite(){
  const fallback='https://www.youtube.com/watch?v=dQw4w9WgXcQ';
  const mainland='https://b23.tv/F1ty7bh';
  let popup=null;
  try{popup=window.open('about:blank','_blank');if(popup)popup.opener=null;}catch{}
  const controller=new AbortController();
  let timer;
  const timeout=new Promise(resolve=>{timer=setTimeout(()=>{controller.abort();resolve(null);},2500);});
  let country=null;
  try{
    country=await Promise.race([timeout,(async()=>{
      const response=await fetch('https://ipwho.is/',{signal:controller.signal,credentials:'omit',referrerPolicy:'no-referrer',cache:'no-store',redirect:'error'});
      if(!response.ok)return null;
      const data=await response.json();
      return data&&data.success===true&&typeof data.country_code==='string'?data.country_code:null;
    })()]);
  }catch{}finally{clearTimeout(timer);controller.abort();}
  const destination=country==='CN'?mainland:fallback;
  // If a popup was blocked, preserve a usable result in the current tab.
  if(popup){try{if(!popup.closed)popup.location.replace(destination);}catch{}}
  else window.location.assign(destination);
}
function renderAboutSettings(){
  return '<div class="about-header"><span class="budian about-mascot" aria-hidden="true"></span><div><h3>budian harness</h3><p>'+t('让想法，开始构建。')+'</p><p class="about-version-line">'+releaseVersionText()+'</p></div></div><div class="about-links"><button type="button" class="about-row about-link-button" data-do="about-agreement"><span><strong>'+t('用户协议')+'</strong><small>'+t('使用条款与约定 · 正式版')+'</small></span>'+icon('chevron')+'</button><a class="about-row" href="https://github.com/zerobudian/budian-harness" target="_blank" rel="noopener noreferrer"><span><strong>'+t('GitHub 仓库')+'</strong><small>github.com/zerobudian/budian-harness</small></span><span class="about-address" aria-hidden="true">↗</span></a></div>'+updateAboutMarkup()+'<div class="about-feedback"><div class="agent-info-heading">'+t('联系我们')+'</div><a href="mailto:zerobudian@gmail.com?subject=%E4%BD%BF%E7%94%A8%E4%BD%93%E9%AA%8C%E5%8F%8D%E9%A6%88" class="about-row"><span><strong>'+t('使用体验与建议')+'</strong><small>'+t('分享你对产品的想法')+'</small></span><span class="about-address">zerobudian@gmail.com</span></a><a href="mailto:zerobudian@gmail.com?subject=Bug%20%E5%8F%8D%E9%A6%88" class="about-row"><span><strong>'+t('Bug 反馈')+'</strong><small>'+t('告诉我们遇到的问题')+'</small></span><span class="about-address">zerobudian@gmail.com</span></a></div><section class="about-website" aria-labelledby="aboutWebsiteHeading"><div class="agent-info-heading" id="aboutWebsiteHeading">'+t('官方网站')+'</div><button type="button" class="about-row about-link-button about-website-row" data-do="about-website" aria-label="'+escapeHTML(t('项目官网')+' · '+t('budian harness 官网')+' · '+t('将在新标签页打开'))+'"><span class="about-website-copy"><span class="about-website-title"><strong>'+t('项目官网')+'</strong><span class="about-website-domain">'+t('budian harness 官网')+'</span></span><small>'+t('访问 budian harness 官方网站')+'</small></span><span class="about-external" aria-hidden="true">↗</span></button></section>';
}
let updateStateCache=null, updateAutoStarted=false, updateActionBusy=false, updateAutoChecking=false, updateAutoTimer=null;
const UPDATE_AUTO_CHECK_INTERVAL_MS=60*60*1000;
function updateTimeText(iso){
  try{
    if(!iso)return '';
    const date=new Date(iso),lang=typeof budianLang==='function'?budianLang():'zh';
    if(Number.isNaN(date.getTime()))return String(iso);
    return date.toLocaleString(lang==='en'?'en-US':'zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
  }catch{return String(iso||'');}
}
function updateStatusText(state){
  if(!state)return t('尚未检查更新');
  if(state.update_available&&state.latest)return t('发现新版本 {version}',{version:state.latest.version})+(state.skipped?' · '+t('已跳过此版本'):'');
  if(state.skipped_version)return t('已跳过版本 {version}',{version:state.skipped_version});
  if(state.last_check_at)return t('上次检查：{time}',{time:updateTimeText(state.last_check_at)});
  return t('尚未检查更新');
}
function updateAboutMarkup(){
  return '<div class="about-updates"><div class="agent-info-heading">'+t('版本更新')+'</div><div class="about-update-row"><div class="about-update-copy"><strong>'+t('检查与管理更新')+'</strong><small class="about-update-status" id="updateStatus">'+escapeHTML(updateStatusText(updateStateCache))+'</small></div><div class="about-update-actions">'+button('update-check',t('检查更新'),undefined,'secondary')+button('update-manual',t('手动更新'),undefined,'secondary')+'</div></div></div>';
}
function updateStatusLine(state){
  updateStateCache=state||updateStateCache;
  const el=$('updateStatus');
  if(el)el.textContent=updateStatusText(updateStateCache);
}
async function updateFetch(path,options){
  const init=Object.assign({cache:'no-store',headers:{Accept:'application/json'}},options||{});
  if(init.body!==undefined&&typeof init.body!=='string')init.body=JSON.stringify(init.body);
  if(init.body!==undefined)init.headers['Content-Type']='application/json';
  const response=await fetch(path,init);
  let data=null;
  try{data=await response.json();}catch{}
  if(!response.ok){
    const detail=data&&typeof data.detail==='string'&&data.detail?data.detail:('HTTP '+response.status);
    throw new Error(detail);
  }
  return data||{};
}
async function refreshUpdateStateLine(){
  try{updateStatusLine(await updateFetch('/api/update/state'));}catch{}
}
function updateNotesMarkup(latest){
  const entries=latest&&Array.isArray(latest.changelog)?latest.changelog:[];
  const entry=entries.find(item=>item&&item.version===latest.version)||entries[0];
  const changes=entry&&Array.isArray(entry.changes)?entry.changes:[];
  if(!changes.length)return '<p class="settings-note">'+t('暂无更新说明')+'</p>';
  return '<ul class="update-notes">'+changes.map(change=>'<li>'+escapeHTML(String(change))+'</li>').join('')+'</ul>';
}
function updateReleaseUrl(data){
  const fallback='https://github.com/zerobudian/budian-harness/releases/latest';
  const url=data&&typeof data.release_url==='string'?data.release_url:fallback;
  return /^https:\/\/github\.com\/zerobudian\/budian-harness\/releases(?:\/|$)/.test(url)?url:fallback;
}
function openUpdateDialog(data){
  const latest=data&&data.latest?data.latest:{};
  const current=data&&data.current_version?data.current_version:APP_VERSION;
  const version=latest.version||'';
  const released=latest.released_at?String(latest.released_at).slice(0,10):'';
  const canApply=!(data&&data.can_apply===false);
  const releaseUrl=updateReleaseUrl(data);
  const content='<div class="update-dialog">'+
    '<p class="update-summary">'+t('当前版本：{current} → {latest}',{current:escapeHTML(current),latest:escapeHTML(version)})+'</p>'+
    (released?'<p class="meta">'+t('发布日期：{date}',{date:escapeHTML(released)})+'</p>':'')+
    (data&&data.skipped?'<p class="settings-note">'+t('此版本已被跳过；你仍可手动更新。')+'</p>':'')+
    '<h3>'+t('更新日志')+'</h3>'+updateNotesMarkup(latest)+
    '<p class="settings-note">'+t(canApply?'更新会下载源码并校验 sha256，随后重启本地服务；当前对话页面会短暂断开。':'当前运行方式无法自动更新；请前往 GitHub Releases 下载并安装新版本。')+'</p>'+
    '<div class="actions update-dialog-actions">'+
    '<button type="button" class="secondary" data-do="update-skip" data-value="'+escapeHTML(version)+'">'+t('跳过此版本')+'</button>'+
    (canApply
      ? '<button type="button" class="primary" data-do="update-apply" data-value="'+escapeHTML(version)+'">'+t('更新')+'</button>'
      : '<button type="button" class="primary" data-do="update-release" data-value="'+escapeHTML(releaseUrl)+'">'+t('前往 GitHub 下载')+'</button>')+
    '</div></div>';
  dialog(t('发现新版本 {version}',{version:escapeHTML(version)}),content);
}
function updateProgressText(state,detail){
  const messages={starting:t('正在启动更新维护进程…'),pulling:t('正在拉取源码并校验 sha256…'),applying:t('校验通过，正在应用更新…'),restarting:t('更新已应用，正在重启服务…'),completed:t('更新完成，正在重新加载…'),failed:t('更新失败')};
  return messages[state]||detail||t('更新状态');
}
function renderUpdateProgress(state,detail){
  const failed=state==='failed';
  const message=$('updateProgressMessage'),details=$('updateProgressDetail'),spinner=$('updateProgressSpinner'),close=$('updateProgressClose');
  if(message)message.textContent=updateProgressText(state,detail);
  if(details)details.textContent=detail||'';
  if(spinner)spinner.hidden=failed||state==='completed';
  if(close)close.hidden=!failed;
}
function openUpdateProgressDialog(){
  dialog(t('正在更新'),'<div class="update-progress"><p class="update-progress-message" role="status"><span class="spinner" id="updateProgressSpinner" aria-hidden="true"></span><span id="updateProgressMessage">'+t('正在启动更新维护进程…')+'</span></p><p class="update-progress-detail" id="updateProgressDetail"></p><div class="actions"><button type="button" class="primary" id="updateProgressClose" data-do="close-dialog" hidden>'+t('关闭')+'</button></div></div>');
}
async function pollUpdateStatus(){
  for(let attempt=0;attempt<300;attempt++){
    try{
      const status=await updateFetch('/api/update/status');
      if(status.state==='completed'){
        renderUpdateProgress('completed','');
        window.setTimeout(()=>{try{location.reload();}catch{}},700);
        return;
      }
      if(status.state==='failed'){
        renderUpdateProgress('failed',status.error||t('更新失败'));
        return;
      }
      renderUpdateProgress(status.state||'starting','');
    }catch(_){
      renderUpdateProgress('restarting',t('服务正在重启…'));
    }
    await new Promise(resolve=>window.setTimeout(resolve,1000));
  }
  renderUpdateProgress('failed',t('更新等待超时'));
}
async function applyUpdate(version){
  openUpdateProgressDialog();
  try{
    await updateFetch('/api/update/apply',{method:'POST',body:{version:String(version||'')}});
    pollUpdateStatus();
  }catch(error){
    renderUpdateProgress('failed',error&&error.message?error.message:t('更新失败'));
  }
}
async function runUpdateCheck(manual){
  updateStatusLine(Object.assign({},updateStateCache||{},{last_check_at:null}));
  const el=$('updateStatus');if(el)el.textContent=t('正在检查更新…');
  try{
    const result=await updateFetch('/api/update/check',{method:'POST',body:{force:true}});
    updateStatusLine(result);
    if(!(result.update_available&&result.latest)){toast(t('已是最新版本'));return;}
    if(manual&&result.can_apply!==false){await applyUpdate(result.latest.version);return;}
    openUpdateDialog(result);
  }catch(error){
    const detail=error&&error.message?error.message:t('无法连接更新服务，请稍后重试');
    toast(t('检查更新失败：{detail}',{detail}));
    refreshUpdateStateLine();
  }
}
async function skipUpdateVersion(version){
  try{
    const result=await updateFetch('/api/update/skip',{method:'POST',body:{version:String(version||'')}});
    updateStatusLine(result);
    closeDialog();
    toast(t('已跳过版本 {version}',{version:version}));
  }catch(error){
    toast(error&&error.message?error.message:t('更新失败'));
  }
}
function stopAutoUpdateChecks(){
  if(updateAutoTimer===null)return;
  try{clearInterval(updateAutoTimer);}catch(_){}
  updateAutoTimer=null;
}
function scheduleAutoUpdateChecks(){
  if(updateAutoTimer!==null||typeof setInterval!=='function')return;
  updateAutoTimer=setInterval(()=>{runAutoUpdateCheck();},UPDATE_AUTO_CHECK_INTERVAL_MS);
  // Node/测试环境返回 Timer 对象；不阻止页面或测试进程退出。浏览器返回数字 ID。
  if(updateAutoTimer&&typeof updateAutoTimer.unref==='function')updateAutoTimer.unref();
}
async function runAutoUpdateCheck(){
  if(updateAutoChecking||updateActionBusy)return;
  updateAutoChecking=true;
  try{
    const result=await updateFetch('/api/update/check',{method:'POST',body:{force:false}});
    updateStatusLine(result);
    if(result.checked&&result.update_available&&!result.skipped&&result.should_prompt&&result.latest){
      const dlg=$('dialog');
      // 用户已打开任意弹窗或正在手动检查/更新时不叠加提示；状态行仍会刷新。
      if(!updateActionBusy&&!(dlg&&dlg.open))openUpdateDialog(result);
    }
  }catch(_){
  }finally{
    updateAutoChecking=false;
  }
}
async function maybeAutoCheckUpdates(){
  if(updateAutoStarted)return;
  updateAutoStarted=true;
  scheduleAutoUpdateChecks();
  await runAutoUpdateCheck();
}
window.maybeAutoCheckUpdates=maybeAutoCheckUpdates;
try{if(typeof window.addEventListener==='function')window.addEventListener('beforeunload',stopAutoUpdateChecks);}catch(_){}
function agreementCopyMarkup(){
  const section=(title,body)=>'<h3>'+t(title)+'</h3><p>'+t(body)+'</p>';
  return '<div class="agreement-copy">'+
    '<p class="agreement-meta">'+t('正式版 · 更新日期：2026年12月16日 · 版本 {version}',{version:APP_VERSION})+'</p>'+
    section('一、协议说明','本协议为 budian harness（以下简称“本产品”）用户协议的正式版。使用本产品前，请阅读并理解本协议全部内容；开始使用本产品，即表示你同意受本协议约束。如不同意，请停止使用。')+
    section('二、合法使用与用户确认','请合法使用本产品，并遵守适用的法律法规及第三方服务条款。你需要确认自己有权访问和处理所选择的文件、工作区与账号。')+
    section('三、用户责任','你需要对授权代理执行的操作以及使用生成结果的方式负责。请在执行重要操作前后检查相关文件、命令与生成结果；本产品按现状提供，不保证模型输出准确、完整。')+
    section('四、代理与工具','代理可能读取或修改文件、执行命令和访问网络。请根据任务选择权限，并检查重要操作及生成结果；你应对自己授权的操作负责。')+
    section('五、模型与第三方服务','你可以连接自己的模型供应商。相关服务、使用额度和数据处理受对应供应商的条款约束；请妥善管理 API Key 与登录凭据。')+
    section('六、适用法律与用户权利','本产品的使用应遵守你所在地适用的法律法规。若本协议与适用法律中的强制性规定冲突，以该规定为准；本协议不排除或限制法律赋予你的消费者、隐私及其他不可放弃的权利。')+
    section('七、免责声明与责任限制','在法律允许的最大范围内，本产品按“现状”和“可用状态”提供，不保证模型输出准确完整、工具执行持续可用或适合特定用途。对于模型生成内容、你授权的文件与命令操作、第三方服务、网络或系统故障及不可抗力造成的损失，我们在法律允许免责的范围内概不负责；依法不得免除或限制的责任除外。')+
    section('八、反馈与联系','如有使用体验建议、问题或疑问，可通过关于页面提供的邮箱联系我们。')+
    '</div>';
}

function renderModelEditLevels(){
  $('efforts').innerHTML=modelEditLevels.map((level,i)=>'<span class="effort" draggable="true" data-settings-effort="'+escapeHTML(level)+'"><span>'+escapeHTML(level)+'</span>'+
    '<button type="button" data-do="move-setting-effort" data-value="'+i+':-1" aria-label="'+escapeHTML(t('向前移动 {level}',{level}))+'" '+(i===0?'disabled':'')+'>↑</button>'+
    '<button type="button" data-do="move-setting-effort" data-value="'+i+':1" aria-label="'+escapeHTML(t('向后移动 {level}',{level}))+'" '+(i===modelEditLevels.length-1?'disabled':'')+'>↓</button>'+
    '<button type="button" data-do="delete-effort" data-value="'+i+'" aria-label="'+escapeHTML(t('删除 {level}',{level}))+'">×</button></span>').join('');
}

function modelDialog(index){
  if(!settingsDraft||settingsBusy)return;
  stashProviderForm();
  const config=settingsDraft.models[index];
  modelEditLevels=modelNativeEffortLevels(config);
  const searchAllowed=nativeSearchAllowed(settingsDraft);
  const searchNotice=isGoProvider(settingsDraft)?t('OpenCode Go 不提供原生搜索。网页搜索工具需要后端单独配置 DeepSeek Key。'):
    !searchAllowed?t('仅 DeepSeek 官方 API 主机支持原生搜索。'):t('原生搜索使用 DeepSeek 官方 API。');
  dialog(index===-1?t('添加模型'):t('模型设置'),'<form id="modelForm" class="dialog-content" data-index="'+index+'"><label class="field">Model name<input name="name" required value="'+escapeHTML(config?.id||'')+'"></label>'+
    '<label class="field">'+t('上下文窗口')+'<input name="context" type="number" min="1" required value="'+escapeHTML(String(config?.context||''))+'" placeholder="'+t('填写供应商公布的 Token 上限')+'"></label>'+
    '<label class="field">'+t('模型协议')+'<select name="protocol">'+protocolOptions(config?.protocol,true)+'</select></label>'+
    '<div class="checks"><label><input name="image" type="checkbox" '+(config?.image?'checked':'')+'>'+t('图片理解')+'</label>'+
    '<label><input name="search" type="checkbox" '+(!searchAllowed?'disabled':config?.native_search?'checked':'')+'>'+t('原生搜索')+'</label>'+
    '<label><input name="economy" type="checkbox" '+(config?.economy_context?'checked':'')+'>'+t('节约模式 · 384K')+'</label>'+
    '<label><input name="enabled" type="checkbox" '+(config?.enabled!==false?'checked':'')+'>'+t('启用此模型')+'</label></div><p class="quiet">'+searchNotice+'</p>'+
    '<p class="quiet">'+t('关闭后不会出现在模型选择器，但仍保存在供应商配置中。')+'</p>'+
    '<p class="quiet">'+t('开启后把上下文上限压到 384K；关闭后恢复原上限。')+'</p>'+
    (config&&Number(config.context)>0&&Number(config.context)<ECONOMY_CONTEXT_LIMIT?'<p class="quiet">'+t('该模型上限低于 384K，保持原值')+'</p>':'')+
    '<details '+(!modelEditLevels.length?'open':'')+'><summary>'+t('高级配置')+'</summary><p class="quiet">'+t('按供应商支持的顺序填写思考档位，至少保留一档。可拖动或用箭头调整顺序。')+'</p><div id="efforts" class="efforts"></div>'+
    '<label class="field">'+t('思考档位字段')+'<input name="effort_field" value="'+escapeHTML(config?.effort_field||'')+'" placeholder="reasoning_effort" autocomplete="off" spellcheck="false"></label>'+
    '<p class="quiet">'+t('仅 OpenAI Chat 使用；留空则不发送思考档位。Anthropic / Responses 使用协议自带字段。')+'</p>'+
    '<div class="effort-row"><input class="field-control" id="newEffort" aria-label="'+t('思考档位')+'" placeholder="'+t('填写供应商支持的档位')+'">'+button('add-effort',t('添加'),undefined,'secondary')+'</div></details>'+
    '<div class="actions">'+button('close-dialog',t('取消'),undefined,'secondary')+'<button class="primary">'+t('保存模型')+'</button></div></form>');
  renderModelEditLevels();
}

function moveSettingsEffort(from,to){
  if(from===to||!Number.isInteger(from)||!Number.isInteger(to)||from<0||to<0||from>=modelEditLevels.length||to>=modelEditLevels.length)return;
  const [level]=modelEditLevels.splice(from,1);
  modelEditLevels.splice(to,0,level);
  renderModelEditLevels();
}

function clearRevealedKey(){
  const revealed=$('revealedProviderKey');
  if(revealed){revealed.value='';revealed.remove();}
}

async function revealSettingsKey(){
  const form=$('providerForm'),id=settingsDraft?.id;
  if(!form||!id||!settingsDraft.api_key_configured)return;
  const path='/api/providers/'+encodeURIComponent(id)+'/key';
  const dlg=$('dialog');
  const dialogEpoch=Number(dlg?.dataset.dialogEpoch||0);
  const dialogWasOpen=Boolean(dlg?.open);
  try{
    const result=await providerApi(path);
    if($('providerForm')!==form||settingsDraft?.id!==id)return;
    const currentDialog=$('dialog');
    if(dialogWasOpen||!currentDialog||currentDialog.open||Number(currentDialog.dataset.dialogEpoch||0)!==dialogEpoch)return;
    if(result.ok&&result.data?.provider_id===id&&typeof result.data.api_key==='string'&&result.data.api_key){
      dialog(t('已保存的 API Key'),'<div class="dialog-content"><label class="field">API Key<input id="revealedProviderKey" type="text" readonly autocomplete="off" spellcheck="false"></label><p class="quiet">'+t('仅在此窗口临时显示；关闭后清除。')+'</p><div class="actions">'+button('close-dialog',t('关闭'),undefined,'secondary')+'</div></div>');
      $('revealedProviderKey').value=result.data.api_key;
    }else toast(result.ok||result.status===404?t('后端没有可查看的已保存 Key'):t('无法读取已保存 Key'));
  }catch{if($('providerForm')===form)toast(t('无法读取已保存 Key'));}
}

function updateConfiguredProvider(record){
  const index=providerData.configured.findIndex(p=>p.id===record.id);
  if(index===-1)providerData.configured.push(record);else providerData.configured[index]=record;
  renderStrip();
}

async function changeConfiguredProvider(action){
  if(settingsBusy||!settingsDraft)return;
  const p=providerData.configured?.find(provider=>provider.id===settingsDraft.id);
  if(!p)return;
  stashProviderForm();
  closeMenu();
  const remove=action==='delete-provider';
  if(remove&&!await confirmProviderDelete(p))return;
  settingsBusy=true;
  const path='/api/providers/'+encodeURIComponent(p.id);
  const options=remove?{method:'DELETE'}:{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:p.enabled===false})};
  try{
    const result=await providerApi(path+(remove?'':'/enabled'),options);
    if(!result.ok)throw new Error();
    if(remove){
      providerData.configured=providerData.configured.filter(provider=>provider.id!==p.id);
      providerDraftCache.delete(p.id);
      if(typeof providerDraftStates!=='undefined')providerDraftStates.delete(p.id);
      renderStrip();
    }else if(result.data?.id===p.id)updateConfiguredProvider(result.data);
    else throw new Error();
    if(settingsSelectedProviderId===p.id)selectSettingsProvider(remove?providerData.configured[0]?.id:p.id);
    if(!$('settingsPage').hidden&&settingsTab==='模型')renderSettings();
    toast(remove?t('已删除后端供应商配置'):p.enabled===false?t('已启用后端供应商配置'):t('已关闭后端供应商配置'));
  }catch{toast(remove?t('无法删除后端供应商配置'):t('无法更新后端供应商状态'));}
  finally{settingsBusy=false;if($('providerForm'))$('providerForm').querySelector('button[type=submit]')?.removeAttribute('disabled');}
}

function providerRebindMessage(previous,nextBaseUrl,hasNewKey){
  if(!previous||previous.api_key_configured!==true||hasNewKey)return '';
  const oldUrl=String(previous.base_url||'').replace(/\/+$/,'');
  const newUrl=String(nextBaseUrl||'').replace(/\/+$/,'');
  if(!oldUrl||!newUrl||oldUrl===newUrl)return '';
  const host=value=>{try{return new URL(value).host||value}catch{return value}};
  const oldHost=host(oldUrl),newHost=host(newUrl);
  return t('更换 Base URL 后，已保存的 API Key 会随请求发送到新地址，请确认是否继续保存。\n旧：{old}\n新：{new}',{
    old:oldHost===newHost?oldUrl:oldHost,
    new:oldHost===newHost?newUrl:newHost
  });
}

function confirmProviderRebind(message){
  return new Promise(resolve=>{
    providerRebindResolver=resolve;
    dialog(t('确认更换 Base URL'),
      '<div class="dialog-content"><p>'+escapeHTML(message).replace(/\n/g,'<br>')+'</p><div class="actions">'+
      button('cancel-provider-rebind',t('取消'),undefined,'secondary')+
      button('confirm-provider-rebind',t('确认保存'),undefined,'primary')+
      '</div></div>');
    $('dialog').dataset.dialogKind='provider-rebind';
  });
}

function confirmProviderDelete(provider){
  return new Promise(resolve=>{
    providerDeleteResolver=resolve;
    dialog(t('确认删除供应商'),
      '<div class="dialog-content"><p>'+escapeHTML(t('删除供应商“{name}”会同时移除其配置和已保存的 API Key，且无法撤销。',{name:provider.name||provider.id}))+'</p><div class="actions">'+
      button('cancel-provider-delete',t('取消'),undefined,'secondary')+
      button('confirm-provider-delete',t('删除供应商'),undefined,'primary')+
      '</div></div>');
    $('dialog').dataset.dialogKind='provider-delete';
  });
}

async function refreshProvidersForSave(){
  try{
    const result=await providerApi('/api/providers');
    if(!result||!result.ok)return {ok:false};
    if(Array.isArray(result.data?.providers)){
      providerData.configured=result.data.providers;
      return {ok:true,providers:result.data.providers};
    }
    // 兼容只返回空响应的测试桩；有真实列表时绝不使用旧缓存。
    if(Array.isArray(providerData.configured))return {ok:true,providers:providerData.configured};
    return {ok:false};
  }catch(_){return {ok:false};}
}

async function saveSettingsProvider(form){
  if(settingsBusy||!settingsDraft||!providerData.configured)return;
  stashProviderForm();
  const p=settingsDraft,name=p.name.trim();
  if(!name){toast(t('请输入供应商名称'));return;}
  try{if(!['http:','https:'].includes(new URL(p.base_url).protocol))throw new Error();}catch{toast(t('请输入有效的 HTTP(S) Base URL'));return;}
  const baseBody={name,protocol:p.protocol,base_url:p.base_url,enabled:p.enabled,models:p.models.map(m=>({
    ...m,native_search:nativeSearchAllowed(p)&&m.native_search===true
  }))};
  const keyField=form.elements.key;
  const hasNewKey=Boolean(keyField.value);
  const newKey=hasNewKey?String(keyField.value):'';
  const existing=(providerData.configured||[]).some(provider=>provider.id===p.id);
  let previous=null;
  if(existing){
    const fresh=await refreshProvidersForSave();
    if(!fresh.ok){toast(t('无法刷新供应商配置，请重试'));return;}
    previous=(fresh.providers||[]).find(provider=>provider.id===p.id)||null;
  }
  const buildBody=freshPrevious=>{
    const next={...baseBody,models:baseBody.models.map(m=>({...m}))};
    if(hasNewKey)next.api_key=newKey;
    if(existing){
      next.expected_base_url=freshPrevious&&typeof freshPrevious.base_url==='string'?freshPrevious.base_url:'';
      next.expected_key_configured=Boolean(freshPrevious&&freshPrevious.api_key_configured===true);
    }
    return next;
  };
  let rebindWarning=providerRebindMessage(previous,p.base_url,hasNewKey);
  if(rebindWarning&&!await confirmProviderRebind(rebindWarning))return;
  const revealButton=form.querySelector('[data-do="show-key"]');
  settingsBusy=true;
  const submit=form.querySelector('button[type=submit]');
  if(submit)submit.disabled=true;
  try{
    let body=buildBody(previous);
    let options={method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
    delete body.api_key;
    let result=await providerApi('/api/providers/'+encodeURIComponent(p.id),options);
    if(existing&&result.status===409){
      const refreshed=await refreshProvidersForSave();
      if(!refreshed.ok){toast(t('无法刷新供应商配置，请重试'));return;}
      previous=(refreshed.providers||[]).find(provider=>provider.id===p.id)||null;
      rebindWarning=providerRebindMessage(previous,p.base_url,hasNewKey);
      if(rebindWarning&&!await confirmProviderRebind(rebindWarning))return;
      body=buildBody(previous);
      options={method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
      delete body.api_key;
      result=await providerApi('/api/providers/'+encodeURIComponent(p.id),options);
      if(result.status===409){toast(t('供应商配置已被其他窗口修改，请刷新后重试'));return;}
    }
    if(!result.ok||result.data?.id!==p.id){
      if(result.status===409)toast(t('供应商配置已被其他窗口修改，请刷新后重试'));
      else toast(result.status===400||result.status===422?t('后端拒绝配置，请检查供应商与模型字段'):t('后端保存失败，请重试'));
      return;
    }
    keyField.value='';keyField.type='password';
    revealButton?.setAttribute('aria-pressed','false');revealButton?.setAttribute('aria-label',t('显示输入的 API Key'));
    updateConfiguredProvider(result.data);
    providerDraftCache.delete(p.id);
    if(typeof providerDraftStates!=='undefined')providerDraftStates.delete(p.id);
    if(settingsDraft===p)selectSettingsProvider(p.id);
    if(onboardingStep==='provider'&&setupProviderEditing){finishApiSetup();}
    else if(!$('settingsPage').hidden&&settingsTab==='模型')renderSettings();
    const warning=typeof result.data?.warning==='string'?result.data.warning:'';
    toast(warning?t(warning):t('供应商配置已保存到后端'));
  }catch{toast(t('后端保存失败，请重试'));}
  finally{
    settingsBusy=false;
    $('providerForm')?.querySelector('button[type=submit]')?.removeAttribute('disabled');
  }
}

function handleSettingsPageAction(action,value,element) {
  if(action==='open-usage'){if(typeof openUsagePage==='function')openUsagePage();return true;}
  if(action==='close-usage'){if(typeof closeUsagePage==='function')closeUsagePage();return true;}
  if(action==='usage-retry'){if(typeof retryUsagePage==='function')retryUsagePage();return true;}
  if(action==='toggle-cache-prewarm'){toggleCachePrewarm();return true;}
  if(action==='retry-cache-prewarm'){loadAndRenderCachePrewarm(true);return true;}
  if(action==='about-website'){openAboutWebsite();return true;}
  if(action==='install-skill'){const input=$('skillFile');if(input)input.click();return true;}
  if(action==='choose-preset'){beginProviderPreset(value,document.querySelector('[data-do="add-provider"]'));return true;}
  if(action==='choose-preset-site'){const [kind,site]=String(value||'').split(':');startProviderPresetDraft(kind,site);return true;}
  if(action==='settings-provider'){if(!settingsBusy&&settingsSelectedProviderId!==value){stashProviderForm();selectSettingsProvider(value);renderSettings();}return true;}
  if(action==='provider-row-menu'){
    if(settingsBusy)return true;
    if(settingsSelectedProviderId!==value){stashProviderForm();selectSettingsProvider(value);renderSettings();}
    if(!settingsDraft)return true;
    const target=Array.from(document.querySelectorAll('.provider-more')).find(el=>el.dataset.value===value);
    if(target)menu(target,button('settings-toggle-provider',t(settingsDraft.enabled?'关闭供应商':'启用供应商'))+button('settings-delete-provider',t('删除供应商')));
    return true;
  }
  if(action==='settings-retry-providers'){loadProviderData(true);renderSettings();return true;}
  if(action==='settings-toggle-provider'||action==='settings-delete-provider'){changeConfiguredProvider(action.slice(9));return true;}
  if(action==='settings-reveal-key'){revealSettingsKey();return true;}
  if(action==='show-key'&&$('providerKey')){
    const input=$('providerKey'),visible=input.type==='password';
    input.type=visible?'text':'password';
    element.setAttribute('aria-pressed',String(visible));
    element.setAttribute('aria-label',t(visible?'隐藏输入的 API Key':'显示输入的 API Key'));
    return true;
  }
  if(action==='add-effort'&&$('modelForm')){
    const input=$('newEffort'),level=input.value.trim();
    if(level&&!modelEditLevels.includes(level)){modelEditLevels.push(level);renderModelEditLevels();input.value='';}
    input.focus();return true;
  }
  if(action==='delete-effort'&&$('modelForm')){modelEditLevels.splice(Number(value),1);renderModelEditLevels();return true;}
  if(action==='move-setting-effort'&&$('modelForm')){
    const [from,step]=value.split(':').map(Number);
    moveSettingsEffort(from,from+step);
    $('efforts').children[from+step]?.querySelector('button:not(:disabled)')?.focus();return true;
  }
  if(action==='finish-api-setup'){finishApiSetup(value!=='configured');return true;}
  if(action==='configure-api-setup'&&providerData.mode==='router'){
    setupProviderEditing=true;settingsDraft=null;renderSetupProvider();return true;
  }
  if(action==='setup-retry'){loadProviderData(true);showApiSetup();return true;}
  if(action==='setup-preset'){beginProviderPreset(value,element);return true;}
  if(action==='setup-back'){setupProviderEditing=false;settingsDraft=null;settingsSelectedProviderId=null;showApiSetup();return true;}
  if(action==='about-agreement'){dialog(t('用户协议'),agreementCopyMarkup());return true;}
  if(action==='update-check'){if(!updateActionBusy){updateActionBusy=true;runUpdateCheck(false).finally(()=>{updateActionBusy=false;});}return true;}
  if(action==='update-manual'){if(!updateActionBusy){updateActionBusy=true;runUpdateCheck(true).finally(()=>{updateActionBusy=false;});}return true;}
  if(action==='update-skip'){skipUpdateVersion(value);return true;}
  if(action==='update-apply'){applyUpdate(value);return true;}
  if(action==='update-release'){
    closeDialog();
    window.open(updateReleaseUrl({release_url:value}),'_blank','noopener,noreferrer');
    return true;
  }
  if(action==='confirm-provider-rebind'||action==='cancel-provider-rebind'){
    const resolve=providerRebindResolver;providerRebindResolver=null;
    closeDialog();
    if(resolve)resolve(action==='confirm-provider-rebind');
    return true;
  }
  if(action==='confirm-provider-delete'||action==='cancel-provider-delete'){
    const resolve=providerDeleteResolver;providerDeleteResolver=null;
    closeDialog();
    if(resolve)resolve(action==='confirm-provider-delete');
    return true;
  }
  if(action==='toggle-xiaolan'){
    const settings=xiaolanSettingsState();
    xiaolanApplySettings({enabled:!settings.enabled});
    return true;
  }
  if(action==='xiaolan-settings'){openXiaolanSettingsDialog();return true;}
  if(action==='toggle-xiaolan-bubble'){
    const settings=xiaolanSettingsState();
    xiaolanApplySettings({bubble:!settings.bubble});
    return true;
  }
  if(action==='toggle-xiaolan-reduce'){
    const settings=xiaolanSettingsState();
    xiaolanApplySettings({reduceMotion:!xiaolanReduceEffective(settings)});
    return true;
  }
  if(action==='xiaolan-reduce-system'){xiaolanApplySettings({reduceMotion:null});return true;}
  if(action==='xiaolan-reset-defaults'){
    const host=window.xiaolanPetHost;
    if(host&&typeof host.resetDefaults==='function')xiaolanSyncAll(host.resetDefaults());
    else xiaolanApplySettings({size:48,bubble:true,reduceMotion:null,sleepAfter:180000});
    toast(t('已恢复默认值'));
    return true;
  }
  if(action==='xiaolan-reset-position'){
    const host=window.xiaolanPetHost;
    if(!host||typeof host.resetPosition!=='function')return true;
    host.resetPosition().then((pos)=>{if(pos)toast(t('位置已重置'));});
    return true;
  }
  if(action==='language-menu'){menu(element,'<div class="language-menu">'+['简体中文','English'].map(name=>button('choose-language','<span>'+escapeHTML(name)+'</span>'+(name===basicSettings.language?icon('check'):''),name,'language-option')).join('')+'</div>');return true;}
  // 切换语言走 setBudianLang 整页 reload（保存草稿并持久化），不在本地重渲染。
  // 先等待并完成自定义指令保存（含刚触发但尚未返回的 PUT），再整页刷新。
  if(action==='choose-language'){
    const requestedLang=value==='English'?'en':'zh';
    const field=$('instruction');
    basicSettings.instruction=field?field.value:basicSettings.instruction||'';
    closeMenu();
    persistBasicInstructionBeforeReload().then(ok=>{
      if(!ok)return;
      basicSettings.language=value;
      window.setBudianLang(requestedLang);
    });
    return true;
  }
  if(action==='choose-theme'){basicSettings.instruction=$('instruction')?.value||'';applyThemePreference(value);renderSettings();return true;}
  if(action==='close-settings'){
    if(onboardingStep==='provider'&&setupProviderEditing){setupProviderEditing=false;settingsDraft=null;showApiSetup();}
    else closeSettingsPage();
    return true;
  }
  if($('settingsPage').hidden&&!(onboardingStep==='provider'&&setupProviderEditing))return false;
  if(action==='toggle-quick-command'){toggleQuickCommand(value);return true;}
  if(action==='delete-quick-command'){deleteQuickCommand(value);return true;}
  if(action==='settings-tab')stashProviderForm();
  if(action==='delete-model'){
    if(!settingsBusy&&settingsDraft){stashProviderForm();settingsDraft.models.splice(Number(value),1);renderSettings();}
    return true;
  }
  if(action==='toggle-economy'){
    const index=Number(value),model=settingsDraft?.models[index];
    if(!settingsBusy&&model){stashProviderForm();model.economy_context=model.economy_context!==true;renderSettings();}
    return true;
  }
  if(action==='add-provider'){
    if(!settingsBusy&&providerData.configured){stashProviderForm();openProviderPresetMenu(element);}
    return true;
  }
  if(action==='close-dialog'&&$('revealedProviderKey')){clearRevealedKey();closeDialog();return true;}
  if(action==='close-dialog'&&$('modelForm')){closeDialog();return true;}
  return false;
}
function handleSettingsPageSubmit(form,data) {
  if(form.id==='quickCommandForm'){
    const trigger=data&&typeof data.get==='function'?data.get('trigger'):$('quickCommandTrigger')?.value;
    const prompt=data&&typeof data.get==='function'?data.get('prompt'):$('quickCommandPrompt')?.value;
    addQuickCommandFromInputs(trigger||'',prompt||'');
    return true;
  }
  if(form.id==='modelForm'){
    if(!settingsDraft||settingsBusy)return true;
    const index=Number(form.dataset.index),id=String(data.get('name')||'').trim(),context=Number(data.get('context'));
    if(!id){toast(t('请输入模型名称'));return true;}
    if(!Number.isSafeInteger(context)||context<=0){toast(t('请输入有效的上下文窗口'));return true;}
    if(!modelEditLevels.length){toast(t('请按模型能力至少配置一个思考档位'));return true;}
    if(settingsDraft.models.some((item,other)=>item.id===id&&other!==index)){toast(t('此供应商已配置同名模型'));return true;}
    const previous=settingsDraft.models[index];
    const config={id,name:previous?.id===id?previous.name:id,context,output:previous?.output??null,
      image:data.has('image'),native_search:nativeSearchAllowed(settingsDraft)&&data.has('search'),
      efforts:[...modelEditLevels],default_effort:(()=>{const kept=modelEditLevels;return kept.includes(previous?.default_effort)?previous.default_effort:kept[0]||'high';})(),
      protocol:data.get('protocol')||null,effort_field:String(data.get('effort_field')||'').trim()||null,economy_context:data.has('economy'),enabled:data.has('enabled')};
    if(index===-1)settingsDraft.models.push(config);else settingsDraft.models[index]=config;
    renderSettings();toast(t('模型已加入草稿，保存供应商后生效'));return true;
  }
  if(form.id==='providerForm'){
    saveSettingsProvider(form);return true;
  }
  return false;
}

// Handle these forms before the legacy bridge's document-capture synchronization.
window.addEventListener('submit',event=>{
  const form=event.target;
  if(form.id!=='providerForm'&&form.id!=='modelForm')return;
  event.preventDefault();event.stopImmediatePropagation();
  handleSettingsPageSubmit(form,form.id==='modelForm'?new FormData(form):null);
},true);

function handleRouteChange(route){
  if(route.page==='usage'){
    if(typeof openUsagePage==='function')openUsagePage({history:false});
    return;
  }
  const wasUsage=typeof hideUsagePage==='function'&&hideUsagePage();
  if(route.page==='settings')renderSettings();
  else if(!$('settingsPage').hidden||wasUsage)closeSettingsPage({fromRoute:true});
}
if(window.BudianRouter&&typeof window.BudianRouter.onRoute==='function'){
  window.BudianRouter.onRoute(handleRouteChange);
}else{
  window.addEventListener('popstate',()=>{
    const hash=location.hash;
    handleRouteChange({page:hash==='#usage'?'usage':hash==='#settings'?'settings':'other'});
  });
}
$('dialog').addEventListener('close',()=>{
  if($('dialog').open)return;
  clearRevealedKey();
  const kind=$('dialog').dataset.dialogKind||'';
  if(kind==='provider-rebind'){
    if(providerRebindResolver){const resolve=providerRebindResolver;providerRebindResolver=null;resolve(false);}
  }else if(kind==='provider-delete'&&providerDeleteResolver){
    const resolve=providerDeleteResolver;providerDeleteResolver=null;resolve(false);
  }
});
function flushSettingsBeforeUnload(){
  try { flushBasicInstruction({keepalive:true}); } catch (_) { /* page unload: best effort */ }
  clearRevealedKey();if($('providerKey'))$('providerKey').value='';
}
window.addEventListener('pagehide',flushSettingsBeforeUnload);
window.addEventListener('beforeunload',flushSettingsBeforeUnload);
document.addEventListener('dragstart',event=>{
  const chip=event.target.closest('[data-settings-effort]');
  if(chip){draggedSettingLevel=chip.dataset.settingsEffort;event.dataTransfer?.setData('text/plain',draggedSettingLevel);}
});
document.addEventListener('dragover',event=>{if(event.target.closest('[data-settings-effort]'))event.preventDefault();});
document.addEventListener('drop',event=>{
  const chip=event.target.closest('[data-settings-effort]');
  if(!chip||draggedSettingLevel===null)return;
  event.preventDefault();
  moveSettingsEffort(modelEditLevels.indexOf(draggedSettingLevel),modelEditLevels.indexOf(chip.dataset.settingsEffort));
  draggedSettingLevel=null;
});
document.addEventListener('dragend',()=>{draggedSettingLevel=null;});
document.addEventListener('change',event=>{
  if(event.target&&event.target.id==='skillFile')uploadSkillFile(event.target);
});
function restoreSettingsPageFromHash(attempt=0){
  const page=window.BudianRouter?window.BudianRouter.current().page:(location.hash==='#settings'?'settings':'');
  if(page!=='settings')return;
  let onboarded=false;
  try{onboarded=localStorage.getItem('budian-onboarded')==='true';}
  catch(_){onboarded=true;}
  if(!onboarded)return;
  if(typeof onboardingStep!=='undefined'&&onboardingStep){
    if(attempt<40)setTimeout(()=>restoreSettingsPageFromHash(attempt+1),50);
    return;
  }
  if($('settingsPage').hidden)renderSettings();
}
setTimeout(()=>restoreSettingsPageFromHash(0),0);

// Startup always follows the OS, independently of the workspace preference.
const startupSystemTheme=matchMedia('(prefers-color-scheme: dark)');
function updateStartupTheme(){
  $('onboarding').dataset.systemTheme=startupSystemTheme.matches?'dark':'light';
}
updateStartupTheme();
startupSystemTheme.addEventListener?.('change',()=>{updateStartupTheme();if(selectedThemePreference()==='system')document.documentElement.dataset.theme=startupSystemTheme.matches?'dark':'light';});

function renderSetupProvider(){
  const previousKey=$('providerKey'),previousProvider=$('providerForm')?.dataset.providerId;
  const choices=[['deepseek','DeepSeek'],['opencode-go','OpenCode Go'],['glm','GLM'],['minimax','MiniMax'],['minimax-mplan','MiniMax M Plan'],['custom',t('自定义供应商')]];
  $('onboardingContent').innerHTML='<div class="api-setup setup-provider-page">'+button('setup-back',t('返回'),undefined,'setup-back')+
    '<h2>'+escapeHTML(t('选择供应商'))+'</h2><div class="setup-provider-choices">'+
    choices.map(([id,name])=>button('setup-preset',escapeHTML(name),id,'setup-provider-choice')).join('')+'</div>'+
    (settingsDraft?providerFormMarkup(settingsDraft):'')+'</div>';
  if(previousKey){
    if(previousProvider===$('providerForm')?.dataset.providerId&&$('providerKey'))$('providerKey').replaceWith(previousKey);
    else previousKey.value='';
  }
}

function showApiSetup(){
  $('onboarding').hidden=false;
  $('onboardingContent').classList.add('api-setup-content');
  const mode=providerData.mode,loading=Boolean(providerData.request),router=mode==='router'&&!loading;
  const configured=router?(providerData.configured||[]).filter(p=>p.enabled!==false&&p.api_key_configured===true&&p.models?.length):[];
  const status=loading?t('正在确认后端运行模式…'):router?(!providerData.configured?t('无法读取后端供应商配置。'):configured.length?t('已配置供应商：{names}。保存配置不代表已验证连接。',{names:configured.map(p=>p.name).join('、')}):t('在供应商设置中添加你的 API 和模型；保存配置不会验证连接。')):
    mode==='preview'?t('当前为静态预览，不接收 API Key 或调用真实供应商。'):
    mode==='mock'?t('当前使用模拟后端，不需要 API Key，也不调用真实供应商。'):
    mode==='deepseek'||mode==='opencode-go'?(providerData.hasKey?t('后端已配置凭据；不需要在此输入。'):t('后端尚未配置凭据，请在后端启动环境中配置。')):
    t('无法确认后端运行模式，请检查后端后再配置供应商。');
  // 手写稿 P15：API 设置步骤文案「添加一个 API 以使用 / 跳过 / 添加供应商」。
  // 动作不变（打开供应商设置/完成引导），仅对齐标题与按钮字面。
  $('onboardingContent').innerHTML='<div class="api-setup"><span class="budian api-logo" aria-hidden="true"></span><div class="api-step">'+t('开始使用 · 1 / 1')+'</div><h2>'+(router?t('添加一个 API 以使用'):t('开始使用 Budian'))+'</h2><p role="status">'+escapeHTML(status)+'</p>'+
    (configured.length?button('finish-api-setup',t('继续使用'),'configured','api-start'):'')+
    (router?(providerData.configured?button('configure-api-setup',t(configured.length?'添加其他供应商':'添加供应商'),undefined,configured.length?'setup-skip':'api-start'):button('setup-retry',t('重新读取'),undefined,'api-start')):'')+
    (!configured.length?button('finish-api-setup',router?t('跳过'):t('进入工作区'),undefined,router?'setup-skip':'api-start'):'')+'</div>';
  if(loading)providerData.request.then(()=>{if(onboardingStep==='provider'&&!$('onboarding').hidden)showApiSetup();});
}

function finishApiSetup(skipped){
  setupProviderEditing=false;settingsDraft=null;settingsSelectedProviderId=null;providerDraftCache.clear();
  if(typeof providerDraftStates!=='undefined')providerDraftStates.clear();
  onboardingStep='';$('onboarding').hidden=true;$('onboardingContent').classList.remove('api-setup-content');
  try{
    localStorage.setItem('budian-onboarded','true');
    // 跳过与配置完成共用 budian-onboarded 防止向导重现；独立标记区分“未配置浏览”。
    if(skipped)localStorage.setItem('budian-onboard-skip','true');
    else localStorage.removeItem('budian-onboard-skip');
  }catch{}
}


/* 2026-12-05：自定义指令此前只是前端草稿（页面明说不会下发），PRD §8 要求它是真设置。
   现在从后端载入已保存值，编辑后失焦即保存到 data_dir/basic.json，并由 runtime 注入系统提示。 */
async function loadBasicSettingsFromBackend() {
  try {
    const result = await providerApi("/api/settings/basic");
    if (result.ok && result.data) {
      if (typeof result.data.custom_instructions === "string") {
        basicSettings.instruction = result.data.custom_instructions;
        basicSettingsSavedInstruction = result.data.custom_instructions;
        const field = $("instruction");
        if (field && !field.value && !basicSettingsDirty) field.value = basicSettings.instruction;
        if (field && field.value !== basicSettingsSavedInstruction) basicSettingsDirty = true;
      }
      if (Array.isArray(result.data.quick_commands)) {
        basicSettings.quick_commands = result.data.quick_commands;
        if (!$("settingsPage").hidden && settingsTab === '快捷指令') renderSettings();
      }
    }
  } catch (_) { /* 后端不可用时保留本地草稿 */ }
}

function ensureBasicSettingsLoaded() {
  if (basicSettingsLoadStarted) return basicSettingsLoadPromise || Promise.resolve();
  basicSettingsLoadStarted = true;
  basicSettingsLoadPromise = loadBasicSettingsFromBackend().finally(() => { basicSettingsLoadPromise = null; });
  return basicSettingsLoadPromise;
}

function basicInstructionNeedsSave(value) {
  if (basicSettingsLastQueuedValue === value) return false;
  if (basicSettingsDirty) return true;
  if (basicSettingsSavedInstruction !== null) return value !== basicSettingsSavedInstruction;
  return value !== String(basicSettings.instruction || "");
}

function saveBasicSettingsToBackend(value, options) {
  let target;
  if (arguments.length === 0 || value === undefined) {
    const field = $("instruction");
    if (!field) return Promise.resolve(false);
    target = String(field.value);
  } else {
    target = String(value);
  }
  basicSettings.instruction = target;
  const seq = ++basicSettingsSaveSeq;
  basicSettingsDirty = true;
  basicSettingsLastQueuedValue = target;
  const run = basicSettingsSaveChain.then(async () => {
    try {
      const init = {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ custom_instructions: target }),
      };
      if (options && options.keepalive) init.keepalive = true;
      const result = await providerApi("/api/settings/basic", init);
      if (!result.ok) throw new Error(String(result.status));
      if (seq === basicSettingsSaveSeq) {
        basicSettingsSavedInstruction = target;
        const field = $("instruction");
        if (!field || field.value === target) basicSettingsDirty = false;
      }
      if (basicSettingsLastQueuedValue === target) basicSettingsLastQueuedValue = null;
      if (typeof toast === "function") toast(t("自定义指令已保存"));
      return true;
    } catch (error) {
      if (basicSettingsLastQueuedValue === target) basicSettingsLastQueuedValue = null;
      if (typeof toast === "function") toast(t("自定义指令保存失败"));
      return false;
    }
  });
  basicSettingsSaveChain = run.catch(() => false);
  return run;
}

function flushBasicInstruction(options) {
  const field = $("instruction");
  if (!field) return basicSettingsSaveChain;
  const value = String(field.value);
  if (!basicInstructionNeedsSave(value)) {
    basicSettings.instruction = value;
    return basicSettingsSaveChain;
  }
  return saveBasicSettingsToBackend(value, options);
}

async function persistBasicInstructionBeforeReload(options) {
  // 同步抓取当前输入框内容；等待保存链期间 DOM 可能已被 closeSettingsPage 清空。
  let snapshot = null;
  const field = $("instruction");
  if (field) {
    snapshot = String(field.value);
    basicSettings.instruction = snapshot;
  }
  if (basicSettingsLoadPromise) await basicSettingsLoadPromise;
  await basicSettingsSaveChain;
  const live = $("instruction");
  const latest = live
    ? String(live.value)
    : (snapshot !== null ? snapshot : String(basicSettings.instruction || ""));
  basicSettings.instruction = latest;
  if (!basicInstructionNeedsSave(latest)) return true;
  return saveBasicSettingsToBackend(latest, { keepalive: true, ...(options || {}) });
}

document.addEventListener("change", (event) => {
  const target = event.target;
  if (target && target.id === "instruction") saveBasicSettingsToBackend();
  if (target && target.id === "xiaolanSleepAfter") xiaolanApplySettings({sleepAfter:Number(target.value)});
});
document.addEventListener("input", (event) => {
  const target = event.target;
  if (target && target.id === "instruction") basicSettingsDirty = true;
  if (!target || target.id !== "xiaolanSize") return;
  const size=Number(target.value);
  const out=$("xiaolanSizeOut");
  if(out)out.textContent=String(size);
  xiaolanApplySettings({size});
});
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => { ensureBasicSettingsLoaded(); }, { once: true });
} else {
  ensureBasicSettingsLoaded();
}
