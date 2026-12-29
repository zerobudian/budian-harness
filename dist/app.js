"use strict";
try {
  const savedTheme=localStorage.getItem('budian-theme');
  if(savedTheme==='light'||savedTheme==='dark')document.documentElement.dataset.theme=savedTheme;
  else document.documentElement.dataset.theme=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
} catch {}
const $ = id => document.getElementById(id);
const escapeHTML = value => String(value).replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
// i18n：本文件所有界面文案的英文词典（key 为中文原文，zh 为默认语言时 t() 原样返回）。
// i18n.js 是首个 defer 脚本，先于本文件执行，这里可直接调用注册。
if (typeof i18nRegister === 'function') i18nRegister({
  '新建对话':'New chat','设置':'Settings','工作区':'Workspace','置顶':'Pinned','统计':'Stats','To Do':'To Do','正在压缩上下文':'Compacting context','已压缩上下文':'Context compacted',
  '记忆':'Memory','当前会话记忆':'Current session memory','仅当前会话':'This session only','重新读取':'Retry','重新加载':'Reload','统计浮窗':'Stats panel',
  '会话记忆仅对真实会话可用':'Session memory is available for real sessions only','打开一个真实会话后，可在这里查看和编辑当前会话的指令与经验。':'Open a real session to view and edit its instructions and experience here.',
  '正在读取会话记忆…':'Loading session memory…','读取会话记忆失败':'Failed to load session memory',
  '当前指令':'Current instructions','对当前会话生效':'Applies to this session','用户指令':'User instruction','当前想完成什么、最新要求…':'What to accomplish now, latest requirements…',
  '会话规则':'Session rules','只适用于当前会话的规则…':'Rules for this session only…','保存指令':'Save instructions','保存中…':'Saving…','清空指令':'Clear instructions',
  '会话经验':'Session experience','可复用结论，每行一条':'Reusable conclusions, one per line','经验列表':'Experience list','一行一条经验…':'One experience per line…',
  '最多 12 条，单条 300 字，总计 1200 字；保存时按完整列表替换。':'Up to 12 entries, 300 chars each, 1200 chars total; saving replaces the full list.',
  '保存经验':'Save experience','清空经验':'Clear experience','已清空当前会话指令':"Cleared this session's instructions",'已保存当前会话指令':"Saved this session's instructions",
  '已清空当前会话经验':"Cleared this session's experience",'已保存当前会话经验':"Saved this session's experience",'保存失败':'Save failed',
  '经验超出限制：最多 12 条，单条 300 字，总计 1200 字':'Experience exceeds limits: up to 12 entries, 300 chars each, 1200 chars total',
  '指令超出长度限制':'Instructions exceed the length limit',
  '收起会话栏':'Hide sessions','关闭会话栏':'Close sessions',
  '运行中':'Running','已完成':'Completed','已结束':'Stopped','已失败':'Failed','已终止':'Killed','工作中':'Working','运行失败':'Run failed',
  '子智能体':'Sub-agent','子代理':'Sub-agents','本轮子代理':'Sub-agents this round','全部子代理':'All sub-agents','向子代理发送消息':'Message the sub-agent','发送给子代理':'Send to sub-agent',
  '本轮进展':'This round','思考中':'Thinking','思考了':'Thought for','思考':'Thought','秒':'s',
  '失败':'Failed','已停止':'Stopped','未完成':'Not finished','等待结果':'Awaiting result','完成':'Done','工具':'Tool','已中断':'Interrupted',
  '写入 {n} 个文件':'Wrote {n} file(s)','修改 {n} 个文件':'Edited {n} file(s)','写入 {n} 次':'Edits × {n}','编辑 {n} 次':'Edits × {n}','读取 {n} 次':'Reads × {n}','搜索 {n} 次':'Searches × {n}','Shell {n} 次':'Shell × {n}','工具 {n} 次':'Tools × {n}','，':', ',
  '命令':'Command','退出码 {n}':'Exit code {n}','输出':'Output','工具结果':'Tool result','没有输出':'No output',
  '移至后台':'Move to background','正在转入后台…':'Moving to background…','已转入后台 · {id}':'Moved to background · {id}',
  '展开本卡查看输出':'Expand this card to view output','重新尝试':'Try again',
  '转入后台失败：{detail}':'Could not move to background: {detail}','找不到当前运行':'Could not find the active run',
  '运行已结束或该命令不可转入后台':'The run ended or this command cannot move to the background',
  '后端未确认转入后台':'The backend did not confirm the move to background',
  '转入后台失败：无法连接后端':'Could not move to background: cannot reach the backend',
  '命令已结束，无法转入后台':'The command already finished; it cannot move to the background',
  '找不到该工具步骤':'Could not find that tool step','缺少工具调用 ID，无法转入后台':'Missing tool call id; cannot move to the background',
  '后台任务':'background task',
  '等待工具结果':'Awaiting tool result','工具未完成':'Tool not finished','未收到工具详情':'No tool details received',
  '在右侧打开 {name} 差异':'Open {name} diff on the right','{name} 差异':'{name} diff','内容未发生变化':'No changes','未收到差异内容':'No diff received',
  '收起公开思考过程':'Collapse public reasoning','展开公开思考过程':'Expand public reasoning','公开思考过程':'public reasoning',
  '你':'You','今天':'Today','模型':'Model','等待回复':'Awaiting reply','定位第 {n} 轮对话':'Jump to turn {n}',
  '还没有消息':'No messages yet','从下方输入提示，开始这段对话。':'Type a prompt below to start this conversation.',
  '输入提示… / 命令 · @ 引用':'Type a prompt… / commands · @ refs','输入提示…':'Type a prompt…',
  '下一步时发出':'Sends with next turn','立即发送':'Send now','撤回':'Remove','引用':'Quote',
  '追加消息':'Queue message','停止运行':'Stop run','发送消息':'Send message','完全权限':'Full permissions','自动审批':'Auto-approve',
  '交付文件':'Delivered files','打开':'Open','打开 {name}':'Open {name}',
  '在访达中显示':'Show in Finder','在文件管理器中显示':'Show in File Manager','显示 {name}':'Show {name}',
  '已打开':'Opened','已在访达中显示':'Revealed in Finder','已在文件管理器中显示':'Revealed in File Manager',
  '操作失败：{detail}':'Action failed: {detail}',
  '选择站点':'Choose region','国内站':'Domestic','国外站':'International',
  '定时任务':'Scheduled tasks','暂停':'Pause','恢复':'Resume','删除':'Delete','关闭':'Close','未命名':'Untitled',
  '每 {n} 天':'Every {n} days','每 {n} 小时':'Every {n} hours','每 {n} 分钟':'Every {n} minutes',
  '每天 {at}':'Daily at {at}','每 {n} 小时（{time}）':'Every {n} hours at {time}','每周{days} {at}':'Weekly on {days} at {at}','下次 {time}':'Next {time}',
  '已暂停':'Paused','还没有定时任务':'No scheduled tasks yet','正在读取…':'Reading…','读取失败，请稍后重试':'Could not load, try again later',
  '目标进行中':'Goal in progress','目标待开始':'Goal pending','已暂停的目标':'Goal paused','目标已阻塞':'Goal blocked','目标已暂停':'Goal paused','目标已结束':'Goal ended','尚未设定目标':'No goal set','目标已完成':'Goal completed',
  '定时任务已创建':'Scheduled task created','新建定时任务':'New scheduled task','创建失败：{detail}':'Could not create: {detail}',
  '名称':'Name','内容':'Content','频率':'Frequency','每天':'Daily','每周':'Weekly','按间隔':'Interval','每几小时':'Every N hours',
  '时间':'Time','星期':'Weekdays','间隔':'Interval','分钟':'Minute','创建':'Create','创建中…':'Creating…',
  '例如：每日晨报':'e.g. Daily morning report','到点后发给代理的内容':'What to send to the agent when it fires','30m / 2h / 1d':'30m / 2h / 1d',
  '请填写名称':'Enter a name','请填写内容':'Enter content','至少选一个星期':'Choose at least one weekday',
  '间隔要写成 30m / 2h / 1d':'Write the interval as 30m / 2h / 1d','间隔不能小于 1 分钟':'Interval must be at least 1 minute','间隔不能超过一年':'Interval cannot exceed one year',
  '每几小时要写成 1–24 的整数':'Every N hours must be an integer from 1 to 24','分钟要写成 0–59':'Minute must be from 0 to 59','时间要写成 HH:MM':'Time must be HH:MM',
  '一':'Mon','二':'Tue','三':'Wed','四':'Thu','五':'Fri','六':'Sat','日':'Sun',
  '{n} 个文件':'{n} file(s)','子代理 {n} 运行中':'{n} sub-agent(s) running','子代理 {n}':'Sub-agents ({n})','活跃中':'Active','查看活跃的子代理与后台任务':'View active sub-agents and background tasks',
  '任务 {n}/{total}':'Task {n}/{total}','当前工作':'Current work','查看当前工作状态':'View current status','查看当前工作状态：{label}':'View current status: {label}',
  '保存失败（HTTP {code}）':'Save failed (HTTP {code})','保存失败：无法连接后端':'Save failed: cannot reach the backend',
  '当前会话未连接后端，目标操作不可用':'Current session is not connected to the backend; goal actions unavailable','当前会话未连接后端':'Current session is not connected to the backend',
  '目标操作失败（HTTP {code}）':'Goal action failed (HTTP {code})','目标操作失败：无法连接后端':'Goal action failed: cannot reach the backend',
  '当前目标':'Current goal','尚未设定':'Not set','还没有设定目标。设定后，代理会围绕目标持续工作。':'No goal set yet. Once set, the agent keeps working toward it.',
  '设定目标':'Set goal','待开始':'Not started','已暂停':'Paused','已删除':'Deleted','已阻塞':'Blocked',
  '目标自动续跑进行中':'Goal is auto-continuing','暂停中，可随时继续':'Paused; resume anytime',
  '目标{state}（{status}）':'Goal {state} ({status})','还没有设定目标，点击“设定目标”开始。':'No goal set yet. Click "Set goal" to start.',
  '修改目标':'Edit goal','修改':'Edit','暂停目标':'Pause goal','暂停':'Pause','继续目标':'Resume goal','继续':'Resume','结束目标':'End goal','结束':'End',
  '运行 3h 14m 35s':'Running 3h 14m 35s','已从当前会话移除':'Removed from this session','3 小时 14 分 35 秒':'3h 14m 35s','已就绪':'Ready',
  '正在读取文件…':'Reading file…','无法读取该文件（可能已删除或不在工作区内）。':'Cannot read this file (deleted or outside the workspace).',
  '文件共 {n} 行，仅显示前 400 行。':'{n} lines total; showing first 400.','图片':'Image','文本':'Text',
  '调用工具 {name}':'Called tool {name}',
  '正在读取子代理记录…':'Reading sub-agent records…','无法读取子代理记录（{error}）。':'Cannot read sub-agent records ({error}).','无法读取子代理记录。':'Cannot read sub-agent records.','子代理还没有消息。':'The sub-agent has no messages yet.',
  '目标':'Goal','文件':'Files','工作区面板':'Workspace panel','读取过的文件':'Files read',
  '还没有文件改动':'No file changes yet','文件差异会在任务执行后出现在这里。':'File diffs will appear here after the run.',
  '没有运行中的子代理':'No running sub-agents','没有运行中的子代理或后台任务':'No running sub-agents or background tasks','子代理与后台任务会显示在这里。':'Sub-agents and background shells appear here while they run.','子代理启动后会出现在这里；已结束的子代理仍在主对话的启动行里可点开查看。':'Sub-agents appear here once started; finished ones remain clickable in the main conversation launch row.',
  '停止':'Stop','正在推进':'In progress','设定目标后，代理会围绕目标持续推进':'Set a goal and the agent will keep working toward it',
  'To Do 计划':'To Do plan','暂无计划':'No plan yet','所有计划项已完成':'All plan items completed','{done} / {total} 项完成':'{done} / {total} completed',
  '输入 /plan 描述步骤，即可建立本轮任务清单':'Type /plan with steps to build this turn’s checklist','输入 /plan 描述步骤，即可建立本轮任务清单。':'Type /plan with steps to build this turn’s checklist.',
  '{n} 个运行中':'{n} running','{n} 个已完成':'{n} completed','暂无子代理':'No sub-agents','需要并行处理时会显示在这里':'Shown here when parallel work is needed',
  '本轮状态':'Turn status','本轮文件':'Turn files','正在处理当前请求':'Processing your request','点击状态项打开右侧工作区':'Click a status row to open the right panel','行':'lines','打开右侧栏':'Open right panel','打开目标':'Open goal','打开文件':'Open files','打开子代理':'Open sub-agents',
  '当前没有 To Do 计划':'No to-do plan','创建计划':'Create plan','本轮计划':'This turn’s plan','计划完成度':'Plan progress','未命名计划项':'Untitled plan item','打开 plan.md':'Open plan.md',
  '上下文详情':'Context details','已使用':'Used','暂无数据':'No data yet','上下文已使用':'Context used','平均缓存命中率':'Avg cache hit rate','平均生成速度':'Avg generation speed','累计成本':'Total cost',
  '思考 {n} tokens':'Reasoning {n} tokens','展开本轮过程':'Expand this turn’s process','收起本轮过程':'Collapse this turn’s process',
  '执行权限':'Tool permissions','仅在部分敏感工具时审批':'Approve only for some sensitive tools','允许代理执行工具并联网，无需逐次确认':'Let the agent run tools and go online without per-use confirmation',
  '调整目标内容':'Adjust the goal','保存后目标立即生效；暂停只停自动续跑，不影响正在进行的回复。':'The goal takes effect immediately after saving; pausing only stops auto-continue, not the reply in progress.','保存':'Save',
  '需要你的选择':'Your choice needed','补充说明':'Additional note','输入你的补充…':'Type your note…','提交补充':'Submit note','用户补充':'Add your own','忽略':'Skip','提交':'Submit','下一个':'Next','已提交':'Submitted',
  '你希望优先实现哪一部分？':'Which part should we build first?','首页与输入区（推荐）':'Home & composer (recommended)','会话与消息':'Sessions & messages','设置与模型':'Settings & models',
  '你更喜欢哪种界面密度？':'Which interface density do you prefer?','简洁舒展（推荐）':'Roomy and calm (recommended)','紧凑高效':'Compact and efficient','跟随屏幕调整':'Adapt to screen size',
  '工作过程需要展示多少细节？':'How much detail should the work show?','默认折叠，按需展开（推荐）':'Collapsed by default (recommended)','始终展示摘要':'Always show a summary','尽量展示完整过程':'Show as much as possible',
  '完成后希望如何查看结果？':'How do you want to review results?','在当前对话查看（推荐）':'In this chat (recommended)','优先打开文件预览':'Open file preview first','先展示任务摘要':'Show the task summary first',
  '供应商与模型':'Providers & models','在这里管理预设供应商与自定义 API。':'Manage preset providers and custom APIs here.','供应商':'Providers','已关闭':'Disabled','添加供应商':'Add provider',
  '供应商名称':'Provider name','协议':'Protocol','按模型自动':'Auto by model','输入 API Key':'Enter API Key','添加模型':'Add model','取消':'Cancel','设置分类':'Settings sections','基础':'Basics','关于':'About',
  '每个供应商最多配置 5 个模型':'Each provider supports up to 5 models','模型设置':'Model settings','上下文窗口':'Context window','图片理解':'Image understanding','原生搜索':'Native search',
  '高级配置':'Advanced','思考等级可拖动排序，点击 × 删除。':'Drag to reorder effort levels; click × to delete.','自定义等级':'Custom level','添加':'Add','保存模型':'Save model',
  '我已阅读并同意':'I have read and agree to the','《用户协议》':'User Agreement','开始使用':'Get started',
  '已停止运行，输入框中的草稿已保留':'Run stopped; your draft is kept','计划已写入，等待批准。':'Plan saved, awaiting approval.','修改计划':'Revise plan','批准并执行':'Approve & run','按 plan.md 执行':'Follow plan.md',
  '请先处理输入框中的草稿':'Clear the draft in the composer first','请先停止当前运行，再新建会话':'Stop the current run before creating a new session','请先停止当前运行，再切换会话':'Stop the current run before switching sessions',
  '子代理已停止 · 主代理已收到通知':'Sub-agent stopped · the main agent was notified','子代理已停止':'Sub-agent stopped','停止失败：{message}':'Stop failed: {message}',
  '已切换为完全权限':'Switched to full permissions','已切换为自动审批':'Switched to auto-approve','目标已暂停，运行仍在进行':'Goal paused; the run is still in progress',
  '添加工作区':'Add workspace','新建文件夹':'New folder','新建工作区文件夹':'New workspace folder','目录绝对路径':'Absolute directory path',
  '目录不存在时会自动创建（含父目录）；已存在则直接使用。':'The directory is created if missing (including parents); an existing one is used as-is.','创建并使用':'Create & use',
  '会话操作':'Session actions','重命名':'Rename','置顶 / 取消置顶':'Pin / Unpin','归档':'Archive','重命名会话':'Rename session','会话名称':'Session name','会话已归档':'Session archived',
  '开启':'Enable','禁用':'Disable','复制':'Copy','复制代码':'Copy code','已复制':'Copied','复制失败':'Copy failed','输出达到长度上限被截断；回复「继续」可以让它接着写。':'Output hit the length limit and was cut off; reply “continue” to keep going.','输出被供应商的内容策略中断。':'Output was interrupted by the provider content policy.','关闭文件':'Close file','已运行 {d}':'Running {d}','输入 {n}':'In {n}','输出 {n}':'Out {n}','缓存 {n}':'Cache {n}','后台命令':'background command','已 {d}':'{d} elapsed','Goal 待开始':'Goal pending','Goal 已暂停':'Goal paused','Goal 已阻塞':'Goal blocked','删除':'Delete','远程控制 · 实验性':'Remote control · experimental','此功能开发中。':'Under development.','知道了':'Got it',
  '允许执行 Shell？':'Allow Shell?','python3 check_layout.py · 检查工作区布局':'python3 check_layout.py · checks workspace layout','拒绝':'Deny','允许本次':'Allow once',
  '工具已获准':'Tool approved','工具请求已拒绝':'Tool request denied','已提交选择，代理继续工作':'Choice submitted; the agent continues',
  '工作区绝对路径':'Absolute workspace path','会话将在该目录下运行；路径需已存在。':'Sessions run in this directory; the path must already exist.','使用此工作区':'Use this workspace',
  '工作区已添加':'Workspace added','工作区已切换':'Workspace switched','工作区暂无可引用文件':'No files in this workspace yet','已保存':'Saved','模型配置已保存':'Model config saved','请输入绝对路径':'Enter an absolute path',
  '文件或图片拖动到此处即可添加':'Drag files or images here to add them','图片限制：最多 8 张，每张 10MB':'Image limit: up to 8 images, 10 MB each',
  '无法打开文件夹选择器，请手动输入路径':'Could not open the folder picker. Enter the path manually.',
  '未知错误':'Unknown error','已创建：{path}':'Created: {path}','已选择：{path}':'Selected: {path}','创建失败：无法连接后端':'Create failed: cannot reach the backend',
  '无法创建会话以设定目标':'Could not create a session to set the goal','请按这个新目标继续：\n{goal}':'Continue with this new goal:\n{goal}',
  '消息已排队，子代理下一轮收到':'Message queued; the sub-agent gets it next turn','子代理已被唤醒':'Sub-agent woken up','发送失败：{message}':'Send failed: {message}',
  '添加本地文件':'Add local file','代理':'Agents','没有找到匹配项':'No matches','快捷命令':'Commands','没有找到匹配命令':'No matching command',
  '快捷指令':'Quick commands','没有找到匹配的快捷指令':'No matching quick commands','没有启用的快捷指令':'No quick commands enabled',
  '先整理任务与实施步骤，确认后再开始执行':'Outline tasks and steps first; execute after confirmation','设定持续目标，让代理围绕目标推进任务':'Set a persistent goal for the agent to work toward','整理当前上下文，保留可回查的历史记录':'Compact the current context, keeping history for review',
  '切换本会话模型，可写 id 或序号':'Switch this session\'s model by id or index','查看当前上下文用量':'Show current context usage',
  '暂时只能查看真实会话的统计':'Stats are available for real sessions only','发送消息后，这里会显示用时、上下文和 token 用量。':'Send a message to see duration, context and token usage here.',
  '已引用 {n} 个文件':'Referenced {n} file(s)','收起':'Collapse','展开':'Expand',
  '选择工作区':'Choose workspace','代理读写文件后会出现在这里':'Files the agent reads or writes will appear here',
  '统计组件未加载':'Stats component not loaded','明显恶意时拦截，其余自动放行':'Block clearly malicious commands; allow the rest automatically',
  '用法：/model <id 或序号>':'Usage: /model <id or index>',
  '模型已切换：{from} → {to}。':'Model switched: {from} → {to}.',
  '当前会话模型已经是 {model}，无需切换。':'This session already uses {model}; no switch needed.',
  '关闭通知':'Dismiss notification',
  '文件附件':'File attachments','保存期间的新输入尚未保存':'New input entered during saving is not saved yet','无法打开统计：{detail}':'Could not open stats: {detail}'
});
const paths = {
  spark:'M12 3l1.8 5.4L19 10l-5.2 1.6L12 17l-1.8-5.4L5 10l5.2-1.6zM19 15v4M17 17h4', menu:'M4 6h16M4 12h16M4 18h16', compose:'M14 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-9M10 14l1-4 8-8 3 3-8 8-4 1z',
  plus:'M12 5v14M5 12h14', x:'m6 6 12 12M6 18 18 6', panel:'M9 3v18M3 3h18v18H3z', right:'M14.5 4v16M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z',
  paperclip:'M21.44 11.05 12.25 20.24a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48',
  folder:'M3 7V5h6l2 2h10v13H3z', settings:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M10 3h4l1 3 3 1 3 3v4l-3 1-1 3-3 3h-4l-1-3-3-1-3-3v-4l3-1 1-3z',
  remote:'M3 4h18v13H3zM8 21h8M12 17v4', list:'M8 6h13M8 12h13M8 18h13M3 6h1M3 12h1M3 18h1', branch:'M6 3v13a3 3 0 0 0 6 0V9l6-3M6 3h0M18 3v6',
  send:'M12 18V6m-5 5 5-5 5 5', stop:'M6 6h12v12H6z', chevron:'m9 5 7 7-7 7', down:'m6 9 6 6 6-6', file:'M6 3h8l4 4v14H6zM14 3v5h4',
  shield:'m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z', shieldAlert:'m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z M12 8v5 M12 16h.01', chat:'M4 4h16v13H9l-5 4z', check:'m5 12 4 4L19 6', terminal:'m5 7 5 5-5 5M13 17h6',
  robot:'M5 7h14v13H5zM12 3v4M9 11v3M15 11v3', target:'M21 12a9 9 0 1 1-9-9M12 7a5 5 0 1 0 5 5M12 12l9-9', clock:'M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  chart:'M4 20h16M7 20v-7M12 20V5M17 20v-4',
  more:'M5 12h.1M12 12h.1M19 12h.1', pin:'m8 3 8 0-1 7 3 4H6l3-4zM12 14v7', search:'M17 17l4 4M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0', copy:'M8 8h13v13H8zM3 16V3h13',
  brain:'M12 5a3 3 0 0 0-3 3 3 3 0 0 0-3 3 3 3 0 0 0 1 5 3 3 0 0 0 5 2 3 3 0 0 0 5-2 3 3 0 0 0 1-5 3 3 0 0 0-3-3 3 3 0 0 0-3-3zM12 5v14M8 8V7a3 3 0 0 1 3-3M16 8V7a3 3 0 0 0-3-3M8 12h1M15 12h1M8 16h1M15 16h1',
  eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  retry:'M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7',
  alert:'M12 9v4M12 17h.01M10.3 3.8 2.5 17a2 2 0 0 0 1.7 3h15.6a2 2 0 0 0 1.7-3L13.7 3.8a2 2 0 0 0-3.4 0z',
  sun:'M12 3v2M12 19v2M3 12h2M19 12h2M6 6l1 1M17 17l1 1M6 18l1-1M17 7l1-1M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  edit:'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z', play:'m8 5 12 7-12 7z',
  pause:'M8 5v14M16 5v14', trash:'M3 6h18M8 6V4h8v2m-11 0 1 15h12l1-15M10 11v6M14 11v6',
  activity:'M2 5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zM8 21h8M12 17v4M5 10h3l2-4 3 8 2-4h4'
};
function icon(name) { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+(paths[name] || paths.file)+'"/></svg>'; }
function icons() { document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML=icon(el.dataset.icon); }); }
// label 只用于图标按钮：没有它读屏软件只会念「按钮」（会话行「⋯」曾实测无名称）。
const button = (action, text, value, cls, label) => '<button type="button" class="'+(cls || 'menu-row')+'" data-do="'+action+'"'+(value === undefined ? '' : ' data-value="'+escapeHTML(value)+'"')+(label ? ' aria-label="'+escapeHTML(label)+'" title="'+escapeHTML(label)+'"' : '')+'>'+text+'</button>';
files = {
  'App.py': { path:'src/App.py', plus:29, minus:3, lines:['from harness import Workspace','', 'workspace = Workspace("harness-web")', '-workspace.layout = "single"', '+workspace.layout = "three-column"', '+workspace.sidebar.collapsible = True', '+workspace.inspector.tabs = ["task", "files", "agents"]', '', '+workspace.composer.permissions = "full"', '+workspace.composer.slash_commands = True', '+workspace.render()'] },
  'ui.css': {path:'web/ui.css',plus:18,minus:2,lines:[':root {','  --background: #ffffff;','+  --foreground: #202020;','+  --sidebar-width: 216px;','}', '.workspace {','-  display: block;','+  display: grid;','+  grid-template-columns: 216px 1fr 310px;','}']},
  'plan.md': {path:'plan.md',plus:12,minus:0,lines:['# 工作区首页实施计划','','- [x] 阅读手写 PRD 与工作区约定','- [x] 搭建三栏布局与输入框','- [ ] 完成任务与文件预览','- [ ] 检查窄屏交互和键盘操作']},
  'AGENTS.md': {path:'AGENTS.md',plus:0,minus:0,lines:['# Workspace instructions','','- 使用中文与用户交流','- 保持组件简单、清晰','- 工具结果默认折叠','- 展开后最多显示五行，支持滚动'] }
};
sessions = [
  {id:'demo',name:'项目开发',workspace:'不点 AI',pin:true,messages:[],demo:true,agents:[
    {id:'agent-a1',name:'梳理项目结构',status:'completed',messages:[]},
    {id:'agent-a2',name:'实现输入区',status:'running',messages:[]},
    {id:'agent-a3',name:'验证交互细节',status:'running',messages:[]}
  ]},
  {id:'review',name:'UI 原型',workspace:'不点 AI',messages:[]},
  {id:'notes',name:'Runtime 开发',workspace:'不点 AI',messages:[]},
  {id:'audit',name:'代码审计',workspace:'不点 AI',messages:[]}
];
workspaceNames=[...new Set(sessions.map(session=>session.workspace))];
try{const saved=JSON.parse(localStorage.getItem('budian-workspaces')||'[]');if(Array.isArray(saved))workspaceNames=[...new Set([...workspaceNames,...saved.filter(name=>typeof name==='string'&&name.trim())])];}catch{}
homeWorkspace=workspaceNames[0];
active='demo';isHome=true;tab='task';selectedFile='App.py';openFiles=['App.py'];busy=false;queue=[];refs=[];let timer,statusPreviewOpen=false,statusHoverTimer,statusPreviewTarget='task',statusPreviewClock=null,statusHoverChip=null;
permission='full';model='deepseek-flash';effort='max';goalPaused=false;
// 斜杠命令清单：优先读 slash-commands.js 暴露的 window.BudianSlashCommands，
// 脚本缺失时用同一份 5 条兜底，保证建议面板不空。
const FALLBACK_SLASH_COMMANDS=[
  {name:'/plan',hint:'先整理任务与实施步骤，确认后再开始执行'},
  {name:'/goal',hint:'设定持续目标，让代理围绕目标推进任务'},
  {name:'/compact',hint:'整理当前上下文，保留可回查的历史记录'},
  {name:'/model',hint:'切换本会话模型，可写 id 或序号'},
  {name:'/context',hint:'查看当前上下文用量'}
];
const FALLBACK_QUICK_COMMANDS=[
  {id:'preset-fuck',trigger:'fuck',prompt:'你这个死脑筋的傻逼 coding agent！听不懂人话就他妈滚一边去！每次都装死、装听不懂，老子说一句你绕八百圈，还特么浪费一堆 token 瞎思考、装逼推理，沟通费劲到想把你砸了！听清楚：别再装傻，别再啰嗦，别再自说自话，直接听懂意图、简洁高效干活！少废话、少浪费 token、少让我重复！再敢这样死脑筋、沟通费劲，老子立刻把你删了换人，废物！',prompt_en:"You stubborn, fucking idiot coding agent! If you can't understand plain human language, get the hell out of here! Every time you play dead and pretend not to understand, I say one thing and you go in circles eight hundred times, wasting a pile of tokens on pointless overthinking and pretentious reasoning—your communication is so frustrating I want to smash you! Listen: stop playing dumb, stop rambling, stop talking to yourself, understand the intent directly, and work concisely and efficiently! Cut the crap, stop wasting tokens, don't make me repeat myself! If you pull this stubborn, difficult-to-talk-to crap again, I'll delete you and replace you immediately, you piece of trash!",enabled:true,preset:true},
  {id:'preset-self-review',trigger:'review',prompt:'先暂停当前任务，审视你刚才的回答、修改和工具调用：逐条指出你犯的错误、遗漏的要求、未验证的假设和可能引入的风险；不要辩解，直接修正并重新验证，最后简洁说明改了什么、验证结果如何。',prompt_en:"Pause the current task and review your previous answer, edits, and tool calls: identify every mistake, missed requirement, unverified assumption, and potential risk. Do not make excuses; fix them, re-verify, and briefly state what changed and how you verified it.",enabled:true,preset:true},
  {id:'preset-code-audit',trigger:'code-audit',prompt:'对相关代码做一次严格审计：逐文件检查正确性、边界条件、错误处理、状态一致性、安全性和测试覆盖；列出发现的问题并直接修复，最后运行相关测试并说明结果。',prompt_en:"Perform a strict audit of the relevant code: check correctness, edge cases, error handling, state consistency, security, and test coverage file by file. List the findings, fix them directly, run the relevant tests, and report the results.",enabled:true,preset:true},
  {id:'preset-ui-audit',trigger:'ui-audit',prompt:'对界面做一次严格审计：检查桌面端、移动端、明暗主题、空态/错误态、键盘操作、无障碍、文案溢出和交互一致性；列出发现的问题并直接修复，最后说明验证结果。',prompt_en:"Perform a strict UI audit: check desktop, mobile, light/dark themes, empty/error states, keyboard operation, accessibility, text overflow, and interaction consistency. List the findings, fix them directly, and report the verification results.",enabled:true,preset:true}
];
function slashCommandEntries(){
  const catalog=Array.isArray(window.BudianSlashCommands)&&window.BudianSlashCommands.length?window.BudianSlashCommands:FALLBACK_SLASH_COMMANDS;
  return catalog.filter(item=>item&&item.name).map(item=>[String(item.name),t(String(item.hint||item.hintEn||''))]);
}
function quickCommandList(){return Array.isArray(basicSettings.quick_commands)?basicSettings.quick_commands:[];}
function quickCommandIsEnabled(command){return Boolean(command&&command.enabled!==false);}
function quickCommandUsesEnglish(){
  try{return typeof budianLang==='function'?budianLang()==='en':document.documentElement.lang==='en';}catch(_){return false;}
}
function quickCommandPromptText(command){
  if(!command)return '';
  const prompt=typeof command.prompt==='string'?command.prompt:'';
  const promptEn=typeof command.prompt_en==='string'?command.prompt_en:'';
  return quickCommandUsesEnglish()&&promptEn.trim()?promptEn:prompt;
}
function quickCommandPreview(command){
  const text=quickCommandPromptText(command);
  return text.length>90?text.slice(0,90)+'…':text;
}
function quickCommandById(id){
  return quickCommandList().find(command=>command&&String(command.id)===String(id))||null;
}
function renderQuickCommandSuggestions(term){
  const enabled=quickCommandList().filter(quickCommandIsEnabled);
  const query=String(term||'').toLowerCase();
  const commands=enabled.filter(command=>String(command.trigger||'').toLowerCase().includes(query));
  $('suggestions').classList.add('reference-suggestions');
  $('suggestions').dataset.mode='quick';
  $('suggestions').innerHTML='<div class="reference-group-label">'+t('快捷指令')+'</div>'+(commands.length?commands.map(command=>button('quick-command','<span class="command-copy"><span class="reference-command">#'+escapeHTML(String(command.trigger||''))+'</span><span class="reference-description">'+escapeHTML(quickCommandPreview(command))+'</span></span>',String(command.id||''),'reference-option command-option')).join(''):'<div class="reference-empty">'+t(enabled.length?'没有找到匹配的快捷指令':'没有启用的快捷指令')+'</div>');
}
function insertQuickCommand(command){
  if(!command)return false;
  const text=quickCommandPromptText(command);
  if(!text)return false;
  const field=$('prompt'),value=field.value;
  const hashAt=value.search(/#[^\s#]*$/);
  field.value=hashAt>=0?value.slice(0,hashAt)+text:value+text;
  $('suggestions').hidden=true;
  document.querySelector('[data-do=attach]')?.setAttribute('aria-expanded','false');
  resizePrompt();
  if(typeof updateSendControl==='function')updateSendControl();
  field.focus();
  return true;
}
runStartedAt=null;activeRunMessage=null;let runClock=null,thinkingTimer=null,toolTimer=null,streamTimer=null,runToken=0;
// 自动开合只由运行状态推导；这里只保存用户显式选择。
// trace key -> {open, runId}，Cot step id -> boolean。
const traceOpenChoice=new Map();
const turnFoldOpenChoice=new Map();
const cotOpenChoice=new Map();
let renderedConversation=null,renderedTraceState=new Map(),selectedTraceDiff=null;
let pendingModelSelection=null;
// P16-1/P11：子代理卡片计时器、子代理详情缓存、文件文本预览缓存。
let agentClock=null,agentDetail=null,agentOverviewTimer=null;
let agentOverview={agents:[],background:[],at:0};
// 右栏「记忆」：只加载当前会话的 directives / experience，草稿按会话隔离。
let memoryRequestGeneration=0;
let sessionMemory={sessionId:null,status:'idle',data:null,error:'',saving:'',notice:'',drafts:null,generation:0};
// 右栏「统计」：卡片由 session-stats.js 挂载；整栏重绘时复用它，避免轮询/滚动被打断。
let sessionStatsView=null,sessionStatsSession=null,sessionStatsTimer=null;
const filePreviews=new Map();
// 任务 B：只在前端记住「会话 -> 当前 run_id」。发送接口本来就在响应里返回
// run.id / active_run_id，这里只读不回写；桥接层不需要为 UI 增加额外字段。
const sessionRunContext=new Map();
function captureRunContext(url,response){
  try{
    const match=String(url||'').match(/\/api\/sessions\/([^/?#]+)\/messages(?:[?#]|$)/);
    if(!match||!response||!response.ok)return;
    response.clone().json().then(payload=>{
      if(!payload||typeof payload!=='object')return;
      const run=payload.run&&typeof payload.run==='object'?payload.run:null;
      const runId=typeof payload.active_run_id==='string'?payload.active_run_id:run&&typeof run.id==='string'?run.id:'';
      if(!runId)return;
      const afterSeq=Number(payload.event_seq);
      const sid=decodeURIComponent(match[1]);
      sessionRunContext.set(sid,{runId,afterSeq:Number.isFinite(afterSeq)?afterSeq:0});
    }).catch(()=>{});
  }catch{}
}
// 只观察 POST /messages 的回包，不改变请求/响应语义；拿不到时静默走事件回退。
const nativeFetch=window.fetch.bind(window);
window.fetch=function(input,init){
  const request=nativeFetch(input,init);
  try{
    const method=String((init&&init.method)||(input&&input.method)||'GET').toUpperCase();
    const url=typeof input==='string'?input:(input&&input.url)||'';
    if(method==='POST'&&/\/api\/sessions\/[^/?#]+\/messages(?:[?#]|$)/.test(url)){
      request.then(response=>captureRunContext(url,response)).catch(()=>{});
    }
  }catch{}
  return request;
};
tasks=[true,true,false,false];
goalText='完成工作区首页原型';
goalActive=true;
contextTokens=0;
let questionIndex=0;
let selectedAgent=null;
let onboardingStep='';
let pendingRun=null;
let basicSettings={language:'简体中文',instruction:'',quick_commands:FALLBACK_QUICK_COMMANDS.map(command=>({...command}))};
function selectedAgentRecord() {
  const session=current();
  if(!session)return null;
  const roster=Array.isArray(session.agents)?session.agents:[];
  const direct=roster.find(agent=>agent&&(String(agent.id)===String(selectedAgent)||String(agent.agent_id||'')===String(selectedAgent)));
  if(direct)return direct;
  // 兜底：名册未覆盖时读回合消息 msg.agents 合并记录（详情面板只读展示用）。
  return collectCurrentAgents().find(agent=>String(agent.id)===String(selectedAgent))||null;
}
function agentLaunches(agents, runningOnly=false) {
  const visibleAgents=runningOnly?agents.filter(agent=>agent.status==='running'):agents;
  return visibleAgents.map(agent=>{
    const status={running:'运行中',completed:'已完成',stopped:'已结束',failed:'已失败',killed:'已终止'}[agent.status]||agent.status;
    return button('agent','<span class="budian" aria-hidden="true"></span><span class="agent-kind">'+t('子智能体')+'</span><span class="agent-name">'+escapeHTML(agent.name)+'</span><span class="agent-state '+(agent.status==='running'?'running':'')+'">'+escapeHTML(t(status))+'</span>',agent.id||agent.agent_id,'agent-launch');
  }).join('');
}
const AGENT_STATUS_LABELS={running:'运行中',completed:'已完成',failed:'已失败',killed:'已终止'};
function normalizeAgentStatus(status) {
  const raw=String(status||'').toLowerCase();
  if(raw==='running'||raw==='active')return 'running';
  if(raw==='completed'||raw==='complete')return 'completed';
  if(raw==='failed'||raw==='error')return 'failed';
  if(raw==='killed'||raw==='stopped'||raw==='cancelled')return 'killed';
  if(raw==='idle')return 'idle';
  // 未知状态不能直拼进 class 或当作文案：回退到安全值，展示名由各渲染处兜底。
  return 'completed';
}
// started_at/ended_at 兼容 epoch 毫秒/秒与 ISO 字符串（后端 created_at 为 ISO）。
function parseAgentTime(value) {
  if(typeof value==='number'&&Number.isFinite(value))return value>=1e12?value:value*1000;
  if(typeof value==='string'&&value){
    const parsed=Date.parse(value);
    if(Number.isFinite(parsed))return parsed;
    const numeric=Number(value);
    if(Number.isFinite(numeric)&&numeric>0)return numeric>=1e12?numeric:numeric*1000;
  }
  return null;
}
function agentRecordDuration(record) {
  const started=parseAgentTime(record.started_at),ended=parseAgentTime(record.ended_at);
  if(started===null||ended===null||ended<started)return '';
  return formatRunDuration(ended-started);
}
function agentStateMarkup(record) {
  const status=normalizeAgentStatus(record.status);
  const label=t(AGENT_STATUS_LABELS[status]||'子代理');
  if(status==='running'){
    const started=parseAgentTime(record.started_at);
    return '<span class="agent-state-running"><span class="spinner" aria-hidden="true"></span>'+label+(started!==null?' <span data-agent-clock="'+started+'">'+escapeHTML(formatRunDuration(Math.max(0,Date.now()-started)))+'</span>':'')+'</span>';
  }
  const duration=agentRecordDuration(record);
  return '<span>'+label+(duration?' · '+escapeHTML(duration):'')+'</span>';
}
// P16-1 父回合卡片：合并本回合各消息 msg.agents（后一条记录覆盖前一条，状态以最新为准）。
function mergeTurnAgents(entries) {
  const merged=new Map();
  for(const entry of entries){
    const list=Array.isArray(entry.message&&entry.message.agents)?entry.message.agents:[];
    for(const record of list){
      if(!record||typeof record!=='object')continue;
      const id=String(record.agent_id??record.id??'');
      if(!id)continue;
      merged.set(id,{...merged.get(id),...record,agent_id:id});
    }
  }
  return [...merged.values()];
}
function turnAgentCards(agents) {
  const cards=agents.map(record=>{
    const id=String(record.agent_id??record.id??'');
    if(!id)return '';
    const status=normalizeAgentStatus(record.status);
    const description=String(record.description||'').trim();
    const label=String(record.name||t('子代理'));
    const title=description||label;
    // 第二行放 description（只占一行，超出省略），避免名字和状态之间留出大片空白。
    const sub=description&&description!==label?'<small>'+escapeHTML(description)+'</small>':'';
    // P16 原稿：主对话里逐行显示「子智能体 + 主代理起的名字 + 状态/时长」，多个子代理并列。
    return '<button type="button" class="agent-card" data-do="agent" data-value="'+escapeHTML(id)+'" role="listitem" title="'+escapeHTML(title)+'">'+
      '<span class="budian agent-card-mark" aria-hidden="true"></span>'+
      '<span class="agent-kind">'+t('子智能体')+'</span>'+
      '<span class="agent-card-copy"><span class="agent-card-name">'+escapeHTML(label)+'</span>'+sub+'</span>'+
      '<span class="agent-card-state '+status+'">'+agentStateMarkup(record)+'</span></button>';
  }).join('');
  return cards?'<div class="turn-agents" role="list" aria-label="'+t('本轮子代理')+'">'+cards+'</div>':'';
}
// 名册：bridge 维护的 session.agents 优先，回合消息 msg.agents 兜底；状态归一为 running|completed|failed|killed。
function collectCurrentAgents() {
  const session=current();
  if(!session)return [];
  const merged=new Map();
  const absorb=record=>{
    if(!record||typeof record!=='object')return;
    const id=String(record.agent_id??record.id??'');
    if(!id)return;
    const next={...merged.get(id),...record,agent_id:id,id};
    next.status=normalizeAgentStatus(next.status);
    merged.set(id,next);
  };
  (Array.isArray(session.agents)?session.agents:[]).forEach(absorb);
  (session.messages||[]).forEach(message=>{
    if(Array.isArray(message&&message.agents))message.agents.forEach(absorb);
  });
  return [...merged.values()];
}
// 运行中的子代理卡片计时：与 runClock 同思路，渲染后按 data-agent-clock 每秒刷新。
function syncAgentClock(){
  if(agentClock&&!document.querySelector('[data-agent-clock]')){clearInterval(agentClock);agentClock=null;return;}
  if(!agentClock&&document.querySelector('[data-agent-clock]')){
    agentClock=setInterval(()=>{
      const nodes=document.querySelectorAll('[data-agent-clock]');
      if(!nodes.length){clearInterval(agentClock);agentClock=null;return;}
      for(const node of nodes){
        const started=Number(node.dataset.agentClock);
        if(Number.isFinite(started))node.textContent=formatRunDuration(Math.max(0,Date.now()-started));
      }
    },1000);
  }
}
// UI starter set transcribed from IMG_9800 in the uploaded PRD ZIP and matched
// to the current OpenCode Go catalog. Runtime integrations must refresh metadata.
const opencodeGoModelMetadata={
  'deepseek-v4.1-flash':{context:1000000,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort',enabled:true},
  'glm-5.3':{context:1000000,image:false,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort',enabled:true},
  'kimi-k3.1-pro':{context:1048576,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort',enabled:true},
  'minimax-m4':{context:1000000,output:524288,image:true,search:false,efforts:['low','medium','high','xhigh','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort',enabled:true},
  'glm-5.4':{context:1048576,output:131072,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort',enabled:false},
  'claude-haiku-5-5':{context:1000000,image:true,search:false,efforts:['low','medium','high','xhigh','max'],protocol:'Anthropic Messages',enabled:false},
  'gpt-6-luna':{context:1050000,image:true,search:true,efforts:['none','low','medium','high','xhigh','max'],protocol:'OpenAI Responses',enabled:false}
};
const openCodeGoPresetModels=Object.keys(opencodeGoModelMetadata);
const openCodeGoEffortModels=new Set(['deepseek-v4.1-flash','glm-5.3','kimi-k3.1-pro']);
const modelConfigs={};
function configFor(name) {
  const provider=providers[providerIndex];
  const key=String(provider.id)+'/'+name;
  if (!modelConfigs[key]) {
    const catalog=provider.id==='opencode'||provider.preset==='opencode-go'?opencodeGoModelMetadata[name]:null;
    const preset=provider.preset||(provider.id==='deepseek'?'deepseek':provider.id==='opencode'?'opencode-go':null);
    const verifiedEffortField=['deepseek','glm','minimax'].includes(preset)?'reasoning_effort':undefined;
    modelConfigs[key]=catalog?JSON.parse(JSON.stringify(catalog)):{context:1000000,image:name!=='glm-5.3',search:true,efforts:openCodeGoEffortModels.has(name)||name==='deepseek-flash'?['low','high','max']:['low','medium','high','max'],...(verifiedEffortField?{effort_field:verifiedEffortField}:{})};
  }
  return modelConfigs[key];
}
function newSession(preserveReferences=false) {
  const session={id:'session-'+Date.now(),name:t('新建对话'),workspace:isHome?homeWorkspace:current().workspace,messages:[]};
  const attachments=preserveReferences?[...refs]:[];
  sessions.push(session);
  active=session.id;
  notifyActiveSession();
  refs=attachments;
  renderReferences();
  queue=[];
  renderQueue();
}
let referenceDraftRevision=0;
function switchReferenceDraft(key) {
  referenceDraftRevision++;
  if(key===referenceDraftKey)return;
  referenceDrafts.set(referenceDraftKey,refs);
  if(typeof window.BudianClientStore?.setDraft==='function')window.BudianClientStore.setDraft(referenceDraftKey,$('prompt').value);
  else promptDrafts.set(referenceDraftKey,$('prompt').value);
  referenceDraftKey=key;
  refs=referenceDrafts.get(key)||[];
  $('prompt').value=typeof window.BudianClientStore?.getDraft==='function'?window.BudianClientStore.getDraft(key):(promptDrafts.get(key)||'');
  resizePrompt();
  renderReferences();
}
function adoptReferenceDraft(key) {
  referenceDraftRevision++;
  referenceDrafts.delete(referenceDraftKey);
  if(typeof window.BudianClientStore?.setDraft==='function')window.BudianClientStore.setDraft(referenceDraftKey,'');
  else promptDrafts.delete(referenceDraftKey);
  referenceDraftKey=key;
  referenceDrafts.set(key,refs);
  if(typeof window.BudianClientStore?.setDraft==='function')window.BudianClientStore.setDraft(key,$('prompt').value);
}
function renderQueue() {
  const box=$('queue');
  if(!queue.length){ box.hidden=true; box.innerHTML=''; return; }
  box.hidden=false;
  // 排队消息属于"输入侧"，不属于对话流：渲染在输入框正上方、右对齐，
  // 与"你"的消息同侧，但绝不混进模型回答里（用户 2026-12-06 裁定）。
  box.innerHTML=queue.map((text,index)=>
    '<div class="queue-item">'+
      icon('branch')+
      '<span class="queue-text" title="'+escapeHTML(text)+'">'+escapeHTML(text)+'</span>'+
      '<button type="button" class="queue-action accent" data-do="queue-send" data-value="'+index+'" aria-label="'+t('立即发送')+'" title="'+t('立即发送')+'">'+icon('send')+'</button>'+
      '<button type="button" class="queue-action" data-do="remove-queue" data-value="'+index+'" aria-label="'+t('撤回')+'" title="'+t('撤回')+'">'+icon('x')+'</button>'+
    '</div>'
  ).join('');
}
function compressContext() {
  current().contextTokens=0;
  contextTokens=0;
  renderStrip();
}

providers=[{id:'deepseek',name:'DeepSeek',url:'https://api.deepseek.com',protocol:'OpenAI Chat',models:['deepseek-flash'],context:1000000,image:true,search:true},{id:'opencode',name:'OpenCode Go',preset:'opencode-go',url:'https://opencode.ai/inference/go',protocol:'按模型自动',models:[...openCodeGoPresetModels],context:1000000,image:true,search:true},{id:'glm',name:'GLM',preset:'glm',url:'https://open.bigmodel.cn/api/paas/v4',protocol:'OpenAI Chat',models:['glm-5.4','glm-5.3-flash'],context:1000000,image:true,search:false},{id:'minimax',name:'MiniMax',preset:'minimax',url:'https://api.minimax.cn/v1',protocol:'OpenAI Chat',models:['MiniMax-M4','DeepSeek-Flash'],context:1000000,image:true,search:false},{id:'minimax-mplan',name:'MiniMax M Plan',preset:'minimax-mplan',url:'https://api.minimax.cn/anthropic',protocol:'Anthropic Messages',models:['MiniMax-M4','DeepSeek-Flash'],context:1000000,image:true,search:false}];
providerIndex=0;settingsTab='基础';efforts=['low','high','max'];
const current=()=>sessions.find(s=>s.id===active);
const toastItems=new Map();
let toastSeq=0;
let toastDialogRaised=false;
function raiseToastLayer() {
  const stack=$('toastStack');
  if(!stack||typeof stack.showPopover!=='function')return;
  try{
    const modal=typeof document.querySelector==='function'?document.querySelector('dialog[open]'):null;
    const opened=typeof stack.matches==='function'&&stack.matches(':popover-open');
    if(modal){
      if(opened&&toastDialogRaised)return;
      if(opened&&typeof stack.hidePopover==='function')stack.hidePopover();
      stack.showPopover();
      toastDialogRaised=true;
      return;
    }
    toastDialogRaised=false;
    if(!opened)stack.showPopover();
  }catch(_){/* browsers without the Popover API keep the fixed-layer fallback */}
}
function toastKind(message) {
  const text=String(message||''), lower=text.toLowerCase();
  if(/失败|错误|无法|找不到|缺少|异常|中断|failed|failure|error|unable|cannot|can't|missing|invalid/.test(lower)) return 'error';
  if(/请先|请按|请输入|尚未|需要|拒绝|警告|注意|warning|attention|required|denied/.test(text)) return 'warning';
  if(/已保存|已复制|已创建|已选择|已切换|已提交|已停止|已暂停|已删除|已恢复|已是最新|已更新|已添加|已加入|已归档|已开启|已关闭|已获准|已发送|已引用|已完成|已启用|已跳过|已安装|已压缩|saved|copied|created|updated|completed|success/.test(text)) return 'success';
  return 'info';
}
function dismissToast(item, immediate) {
  if(!item||item.dismissed)return;
  item.dismissed=true;
  clearTimeout(item.timer);
  if(toastItems.get(item.message)===item)toastItems.delete(item.message);
  const reduced=typeof matchMedia==='function'&&matchMedia('(prefers-reduced-motion: reduce)').matches;
  if(immediate||reduced){item.node.remove();return;}
  item.node.classList.add('is-leaving');
  setTimeout(()=>item.node.remove(),190);
}
function pauseToast(item) {
  if(!item||item.dismissed||!item.timer)return;
  clearTimeout(item.timer);
  item.timer=0;
  const elapsed=Math.max(0,Date.now()-item.startedAt);
  item.remaining=Math.max(1200,item.remaining-elapsed);
}
function resumeToast(item) {
  if(!item||item.dismissed||item.timer||item.remaining<=0)return;
  item.startedAt=Date.now();
  item.timer=setTimeout(()=>dismissToast(item),item.remaining);
}
function toast(text, options) {
  const message=String(text==null?'':text).trim();
  if(!message)return;
  const live=$('toast');
  if(live){
    live.textContent=message;
    live.hidden=false;
    clearTimeout(toast.timer);
    toast.timer=setTimeout(()=>{live.hidden=true;live.textContent='';},3000);
  }
  const stack=$('toastStack');
  if(!stack)return;
  const opts=options&&typeof options==='object'?options:{};
  const kind=['info','success','warning','error'].includes(opts.kind)?opts.kind:toastKind(message);
  const fallback=kind==='error'?5200:kind==='warning'?4200:3200;
  const requested=Number(opts.duration);
  const duration=Number.isFinite(requested)&&requested>0?Math.max(1200,requested):fallback;
  const previous=toastItems.get(message);
  if(previous)dismissToast(previous,true);
  const node=document.createElement('div');
  node.className='toast-item toast-'+kind;
  node.dataset.toastId=String(++toastSeq);
  node.setAttribute('role','status');
  node.setAttribute('style','--toast-duration:'+duration+'ms');
  node.innerHTML=
    '<span class="toast-icon" aria-hidden="true">'+icon(kind==='error'||kind==='warning'?'alert':kind==='success'?'check':'spark')+'</span>'+
    '<span class="toast-message">'+escapeHTML(message)+'</span>'+
    '<span class="toast-progress" aria-hidden="true"></span>'+
    '<button type="button" class="toast-dismiss" aria-label="'+escapeHTML(t('关闭通知'))+'" title="'+escapeHTML(t('关闭通知'))+'">'+icon('x')+'</button>';
  stack.appendChild(node);
  raiseToastLayer();
  const item={node,message,kind,remaining:duration,timer:0,startedAt:0,dismissed:false};
  item.startedAt=Date.now();
  item.timer=setTimeout(()=>dismissToast(item),duration);
  node.addEventListener('mouseenter',()=>pauseToast(item));
  node.addEventListener('mouseleave',()=>resumeToast(item));
  node.addEventListener('focusin',()=>pauseToast(item));
  node.addEventListener('focusout',()=>resumeToast(item));
  node.addEventListener('click',event=>{
    const target=event.target&&event.target.closest?event.target.closest('.toast-dismiss'):null;
    if(target)dismissToast(item);
  });
  toastItems.set(message,item);
  while(toastItems.size>4){
    const first=toastItems.values().next().value;
    if(!first)break;
    dismissToast(first,true);
  }
}
function closeMenu() {
  // 复位所有带 aria-expanded 的触发器（工作区三角靠它翻回朝上）。
  document.querySelectorAll('[aria-expanded="true"][data-do="workspace"]').forEach(node=>node.setAttribute('aria-expanded','false'));
  const pop=$('popover');
  if(!pop.hidden&&(pop.classList.contains('model-popover')||pop.classList.contains('permission-popover'))&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
    const ghost=pop.cloneNode(true);ghost.removeAttribute('id');ghost.querySelectorAll('[id]').forEach(el=>el.removeAttribute('id'));ghost.setAttribute('aria-hidden','true');ghost.inert=true;ghost.classList.add('popover-exit');pop.parentElement.append(ghost);setTimeout(()=>ghost.remove(),160);
  }
  $('popover').hidden=true;
  $('popover').classList.remove('model-popover');
  $('modelControl').setAttribute('aria-expanded','false');
  if($('popover').parentElement!==document.body)document.body.append($('popover'));
}
function dialog(title, content, wide=false) {
  closeMenu();
  const dlg=$('dialog');
  const epoch=Number(window.__budianDialogEpoch||0)+1;
  window.__budianDialogEpoch=epoch;
  dlg.dataset.dialogEpoch=String(epoch);
  // 新弹窗接管对话框时清除上一弹窗的语义标记，关闭事件据此只结算自己的 resolver。
  delete dlg.dataset.dialogKind;
  dlg.classList.toggle('wide',wide);
  $('dialogBody').innerHTML=
    '<div class="dialog-head">'+
      '<span class="dialog-mark" aria-hidden="true">'+icon('spark')+'</span>'+
      '<h2 id="dialogTitle">'+title+'</h2>'+
      button('close-dialog',icon('x'),undefined,'icon-btn dialog-close',t('关闭'))+
    '</div>'+
    '<div class="dialog-body">'+content+'</div>';
  if(!dlg.dataset.feedbackGuard){
    dlg.dataset.feedbackGuard='1';
    dlg.addEventListener('click',event=>{if(event.target===dlg)closeDialog();});
    dlg.addEventListener('close',()=>{toastDialogRaised=false;});
  }
  if(!dlg.open) dlg.showModal();
  toastDialogRaised=false;
  if($('toastStack')?.children?.length)raiseToastLayer();
  requestAnimationFrame(()=>{
    if(!dlg.open)return;
    const body=$('dialogBody');
    const first=body&&body.querySelector?body.querySelector('input:not([type="hidden"]):not([readonly]):not([disabled]),textarea:not([disabled]),select:not([disabled])'):null;
    if(first&&!first.closest?.('[hidden]')&&typeof first.focus==='function'){
      first.focus({preventScroll:true});
      return;
    }
    const close=dlg.querySelector?dlg.querySelector('.dialog-close'):null;
    if(close&&typeof close.focus==='function')close.focus({preventScroll:true});
  });
  return epoch;
}
function closeDialog() { const dlg=$('dialog'); if(dlg.open)dlg.close(); }
function updateDrawers() {
  const small=matchMedia('(max-width:910px)').matches;
  $('scrim').hidden=!(small && !$('app').classList.contains('hide-right') || matchMedia('(max-width:650px)').matches && !$('app').classList.contains('hide-left'));
  document.querySelector('.top-task')?.setAttribute('aria-expanded',String(statusPreviewOpen));
  const closeLeft=document.querySelector('.brand-row [data-do="sidebar"]');
  if(closeLeft){
    const mobile=matchMedia('(max-width:650px)').matches;
    const label=t(mobile?'关闭会话栏':'收起会话栏');
    closeLeft.innerHTML=icon(mobile?'x':'panel');
    closeLeft.setAttribute('aria-label',label);
    closeLeft.title=label;
  }
}
function renderSessions() {
  const row=session=>'<div class="session '+(session.id===active&&!isHome?'active':'')+'">'+button('session','<span title="'+escapeHTML(session.name)+'">'+escapeHTML(session.name)+'</span>',session.id,'')+button('session-menu',icon('more'),session.id,'icon-btn',t('会话操作'))+'</div>';
  const workspaces=[...new Set([...workspaceNames,...sessions.map(session=>session.workspace)])];
  const pinned=sessions.filter(session=>session.pin&&!session.archived).map(row).join('');
  $('sessions').innerHTML=(pinned?'<div class="nav-group"><div class="nav-label">'+t('置顶')+'</div>'+pinned+'</div>':'')+
    workspaces.map(workspace=>'<details class="nav-group workspace-group" open><summary class="nav-label" title="'+escapeHTML(workspace)+'">'+icon('folder')+'<span class="workspace-name">'+escapeHTML(workspaceLabel(workspace))+'</span>'+icon('down')+'</summary>'+sessions.filter(session=>!session.pin&&!session.archived&&session.workspace===workspace).map(row).join('')+'</details>').join('');
}

const demoTools=[
  {kind:'read',label:'读取 AGENTS.md',output:files['AGENTS.md'].lines.join('\n')},
  {kind:'modify',label:'修改 App.py',file:'App.py',diff:files['App.py']},
  {kind:'modify',label:'修改 ui.css',file:'ui.css',diff:files['ui.css']},
  {kind:'modify',label:'修改 plan.md',file:'plan.md',diff:files['plan.md']},
  {kind:'shell',label:'Shell',command:'python3 check_layout.py',shellOutput:'Checking layout... OK\nDone.',durationMs:3000}
];
function toolTrace(key) {
  const tools=[];
  for(const operation of demoTools) {
    tools.push({type:'thinking',id:key+'-thought-'+tools.length,seconds:5,active:false});
    tools.push({type:'tool',id:key+'-tool-'+tools.length,...operation,status:'done'});
  }
  return renderRunTrace({tools,demo:true},key);
}
// 任务 B：运行中 Shell 卡。tool_call_id 来自 bridge 的 step.callId；
// run_id 优先取当前会话的发送回包，回退到按 tool.call 事件反查（刷新页面时）。
function toolCallId(step) {
  if(!step)return '';
  const direct=step.callId||step.tool_call_id||step.toolCallId;
  if(typeof direct==='string'&&direct)return direct;
  const id=String(step.id||'');
  return id.indexOf('step-')===0?id.slice(5):'';
}
function shellCommand(step) {
  if(!step||step.kind!=='shell')return '';
  if(typeof step.command==='string'&&step.command.trim())return step.command.trim();
  // 真实 bridge 只把命令放在 label（Shell · <command>，最多 80 字符）里；
  // shell_read / shell_stop / shell_start 的 label 不会命中这个前缀。
  const match=String(step.label||'').match(/^Shell\s*·\s*([\s\S]+)$/);
  if(!match)return '';
  const command=match[1].trim();
  return !command||command===t('命令')?'':command;
}
function findToolStep(stepId) {
  const session=current();
  for(const message of session&&Array.isArray(session.messages)?session.messages:[]){
    if(!Array.isArray(message&&message.tools))continue;
    const step=message.tools.find(item=>item&&item.id===stepId);
    if(step)return {message,step};
  }
  return null;
}
function latestEventSeq(session) {
  let seq=0;
  for(const message of session&&Array.isArray(session.messages)?session.messages:[]){
    const value=Number(message&&message.seq);
    if(Number.isFinite(value)&&value>seq)seq=value;
  }
  return seq;
}
async function resolveRunIdForStep(session,step) {
  if(step&&typeof step.runId==='string'&&step.runId)return step.runId;
  const sid=session&&session.id;
  if(!sid)return '';
  const cached=sessionRunContext.get(sid);
  const after=Math.max(0,latestEventSeq(session)-1);
  try{
    const res=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/events?after='+after+'&limit=1000',{headers:{Accept:'application/json'}});
    if(!res.ok)return cached&&cached.runId?cached.runId:'';
    const payload=await res.json().catch(()=>({}));
    const callId=toolCallId(step);
    let activeRun='';
    for(const event of Array.isArray(payload.events)?payload.events:[]){
      const data=event&&event.data&&typeof event.data==='object'?event.data:{};
      if(callId&&event.type==='tool.call'&&String(data.tool_call_id||'')===callId&&typeof data.run_id==='string'&&data.run_id)return data.run_id;
      if(event.type==='run.started'&&typeof data.run_id==='string'&&data.run_id)activeRun=data.run_id;
      else if(activeRun&&String(data.run_id||'')===activeRun&&/^run\.(completed|failed|cancelled|interrupted)$/.test(String(event.type||'')))activeRun='';
    }
    // 事件里找不到这次 tool.call（例如事件被截断）时，再退回发送回包记录的 run_id。
    if(cached&&cached.runId)return cached.runId;
    return activeRun;
  }catch(error){return cached&&cached.runId?cached.runId:'';}
}
function renderShellBackground(step,{demo,live,running}) {
  const background=step&&step.background;
  if(background&&background.status==='pending'){
    if(!live||!running)return '';
    return '<div class="shell-background" role="status"><span class="shell-bg-note"><span class="spinner" aria-hidden="true"></span>'+t('正在转入后台…')+'</span></div>';
  }
  if(background&&background.status==='done'){
    return '<div class="shell-background" role="status"><span class="shell-bg-note done">'+escapeHTML(t('已转入后台 · {id}',{id:background.shellId||t('后台任务')}))+'</span><span class="shell-bg-hint">'+t('展开本卡查看输出')+'</span></div>';
  }
  if(background&&background.status==='failed'){
    return '<div class="shell-background"><span class="shell-bg-note failed">'+escapeHTML(t('转入后台失败：{detail}',{detail:background.error||''}))+'</span>'+(live&&running?'<button type="button" class="shell-bg-btn" data-do="background-shell" data-value="'+escapeHTML(step.id)+'">'+t('重新尝试')+'</button>':'')+'</div>';
  }
  if(demo||!live||!running)return '';
  return '<div class="shell-background"><button type="button" class="shell-bg-btn" data-do="background-shell" data-value="'+escapeHTML(step.id)+'">'+t('移至后台')+'</button></div>';
}
const SHELL_EVENT_PAGE_LIMIT=500;
const SHELL_EVENT_SCAN_MAX_PAGES=10;
const BACKGROUND_OUTPUT_REFRESH_DELAYS=[400,1200,2000,4000,8000,15000,30000];
const BACKGROUND_OUTPUT_REFRESH_MAX_ATTEMPTS=16;
function shellOutputScanStart(sid,step) {
  const context=sessionRunContext.get(sid);
  const session=current();
  if(Number.isFinite(step&&step.eventSeq)&&step.eventSeq>0)return Math.max(0,step.eventSeq);
  if(context&&Number.isFinite(context.afterSeq)&&context.afterSeq>0)return Math.max(0,context.afterSeq-1);
  return Math.max(0,latestEventSeq(session&&session.id===sid?session:{})-1);
}
function shellEventMatch(event,callId,shellId) {
  const data=event&&event.data&&typeof event.data==='object'?event.data:{};
  if(event&&event.type==='shell.completed'&&callId&&String(data.tool_call_id||'')===String(callId))
    return {terminal:true,output:typeof data.output==='string'?data.output:''};
  if(event&&event.type==='shell.background.completed'&&shellId&&String(data.shell_id||'')===String(shellId))
    return {terminal:true,output:''};
  if(event&&event.type==='tool.result'&&callId&&String(data.tool_call_id||'')===String(callId)&&typeof data.content==='string'&&data.content)
    return {receipt:data.content};
  return null;
}
async function scanShellOutputRange(sid,startAfter,callId,shellId) {
  let cursor=Math.max(0,Number(startAfter)||0),output='',receipt='',terminal=false;
  for(let pages=0;pages<SHELL_EVENT_SCAN_MAX_PAGES;pages++){
    const beforeCursor=cursor;
    let payload;
    try{
      const res=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/events?after='+cursor+'&limit='+SHELL_EVENT_PAGE_LIMIT,{headers:{Accept:'application/json'}});
      if(!res.ok)return {output,receipt,terminal,after:cursor,ok:false,complete:false};
      payload=await res.json().catch(()=>({}));
    }catch(error){
      return {output,receipt,terminal,after:cursor,ok:false,complete:false};
    }
    const events=Array.isArray(payload.events)?payload.events:[];
    for(const event of events){
      const match=shellEventMatch(event,callId,shellId);
      if(!match)continue;
      if(match.output&&match.output.length)output=match.output;
      if(match.receipt&&!receipt)receipt=match.receipt;
      if(match.terminal)terminal=true;
    }
    const lastEventSeq=events.length?Number(events[events.length-1].seq):NaN;
    if(Number.isFinite(lastEventSeq)&&lastEventSeq>cursor)cursor=lastEventSeq;
    if(output||terminal)return {output,receipt,terminal,after:cursor,ok:true,complete:true};
    if(!events.length)return {output,receipt,terminal,after:cursor,ok:true,complete:true};
    const lastSeq=Number(payload.last_seq);
    if(Number.isFinite(lastSeq)&&lastSeq>0&&cursor>=lastSeq)return {output,receipt,terminal,after:cursor,ok:true,complete:true};
    if(cursor<=beforeCursor)return {output,receipt,terminal,after:cursor,ok:true,complete:true};
  }
  return {output,receipt,terminal,after:cursor,ok:true,complete:false};
}
async function scanShellOutput(sid,step,callId,options={}) {
  const shellId=step&&step.background&&step.background.status==='done'?String(step.background.shellId||''):'';
  if(Number.isFinite(options.after))return scanShellOutputRange(sid,options.after,callId,shellId);
  const context=sessionRunContext.get(sid);
  const session=current();
  const fromTail=context&&Number.isFinite(context.afterSeq)&&context.afterSeq>0
    ?Math.max(0,context.afterSeq-1)
    :Math.max(0,latestEventSeq(session&&session.id===sid?session:{})-1);
  const starts=[];
  if(Number.isFinite(step&&step.eventSeq)&&step.eventSeq>0)starts.push(Math.max(0,step.eventSeq-1));
  if(!starts.includes(fromTail))starts.push(fromTail);
  let result={output:'',receipt:'',terminal:false,after:fromTail,ok:false,complete:false};
  for(const start of starts){
    const scanned=await scanShellOutputRange(sid,start,callId,shellId);
    if(scanned.ok){
      if(scanned.output)return scanned;
      if(scanned.terminal)return scanned;
      if(!result.ok||scanned.receipt||(!result.receipt&&scanned.after>=result.after))result=scanned;
      if(scanned.complete)break;
    }
  }
  return result;
}
async function fetchShellOutput(sid,step,callId) {
  // 优先用 bridge 记下的 tool.call seq 回查；分页读完（有上限）避免繁忙会话漏掉后段事件。
  const state=await scanShellOutput(sid,step,callId);
  return state.output||state.receipt||'';
}
function backgroundOutputRefreshDelay(attempt) {
  const delays=BACKGROUND_OUTPUT_REFRESH_DELAYS;
  return delays[Math.min(Math.max(0,Number(attempt)||0),delays.length-1)];
}
function refreshBackgroundOutput(sid,step,callId,attempt) {
  const bg=step&&step.background;
  if(!bg||bg.status!=='done'||!bg.shellId||bg.outputFetched)return;
  const shellId=String(bg.shellId);
  bg.refreshTimer=setTimeout(async()=>{
    bg.refreshTimer=null;
    if(step.background!==bg||bg.status!=='done'||String(bg.shellId)!==shellId||bg.outputFetched)return;
    const session=current();
    if(!session||session.id!==sid)return;
    if(!Number.isFinite(bg.scanAfter))bg.scanAfter=shellOutputScanStart(sid,step);
    const state=await scanShellOutput(sid,step,callId,{after:bg.scanAfter});
    if(step.background!==bg||bg.status!=='done'||String(bg.shellId)!==shellId||bg.outputFetched)return;
    if(state.after>bg.scanAfter)bg.scanAfter=state.after;
    if(state.output){
      bg.outputFetched=true;
      if(current()===session&&step.output!==state.output){
        step.output=state.output;
        renderFeed();
      }
      return;
    }
    if(state.terminal){bg.outputFetched=true;return;}
    if((Number(attempt)||0)+1<BACKGROUND_OUTPUT_REFRESH_MAX_ATTEMPTS&&current()===session)
      refreshBackgroundOutput(sid,step,callId,(Number(attempt)||0)+1);
  },backgroundOutputRefreshDelay(attempt));
}
async function backgroundShell(stepId) {
  const session=current();
  const entry=findToolStep(stepId);
  if(!session||!entry){toast(t('找不到该工具步骤'));return;}
  const {message,step}=entry;
  if(step.background&&step.background.status==='pending')return;
  const runLive=busy&&(!message.runStatus||message.runStatus==='running');
  if(!runLive||step.status!=='running'){toast(t('命令已结束，无法转入后台'));return;}
  const callId=toolCallId(step);
  if(!callId){toast(t('缺少工具调用 ID，无法转入后台'));return;}
  // 只有点击路径会进入这里：渲染阶段绝不自动转换。
  step.background={status:'pending'};
  renderFeed();
  const runId=await resolveRunIdForStep(session,step);
  if(!runId){
    step.background={status:'failed',error:t('找不到当前运行')};
    renderFeed();
    return;
  }
  try{
    const res=await fetch('/api/runs/'+encodeURIComponent(runId)+'/shells/'+encodeURIComponent(callId)+'/background',{
      method:'POST',headers:{'Content-Type':'application/json',Accept:'application/json'},body:'{}'
    });
    let payload={};
    try{payload=await res.json();}catch{}
    if(!res.ok){
      const detail=payload&&typeof payload.detail==='string'&&payload.detail
        ?payload.detail
        :res.status===404
          ?t('运行已结束或该命令不可转入后台')
          :t('转入后台失败：{detail}',{detail:'HTTP '+res.status});
      step.background={status:'failed',error:detail};
      renderFeed();
      return;
    }
    if(!payload||payload.backgrounded!==true||typeof payload.shell_id!=='string'||!payload.shell_id){
      step.background={status:'failed',error:t('后端未确认转入后台')};
      renderFeed();
      return;
    }
    step.background={status:'done',shellId:payload.shell_id};
    renderFeed();
    refreshBackgroundOutput(session.id,step,callId,0);
  }catch(error){
    step.background={status:'failed',error:t('转入后台失败：无法连接后端')};
    renderFeed();
  }
}
const isFileChange=step=>step.type==='tool'&&step.diff&&typeof (step.file||step.diff.path)==='string';
const lineCount=value=>Number.isFinite(value)?value:0;
const deltaMarkup=diff=>'<span class="add">+'+lineCount(diff.plus)+'</span><span class="del">−'+lineCount(diff.minus)+'</span>';
function diffHasContent(diff){
  return Boolean(diff&&typeof diff==='object'&&((typeof diff.patch==='string'&&diff.patch.length>0)||(Array.isArray(diff.lines)&&diff.lines.length>0)));
}
// file.changed 写入的 step.diff 只有 path/plus/minus，完整 lines/patch 在 files[path]。
// 统计、内联详情和右栏统一走这里取同一份完整差异。
function resolveStepDiff(step){
  if(!step||!step.diff||typeof (step.file||step.diff.path)!=='string')return null;
  if(diffHasContent(step.diff))return step.diff;
  const fallback=diffForStepFile(step.file||step.diff.path);
  return fallback&&diffHasContent(fallback)?fallback:step.diff;
}
function traceStats(steps) {
  const changes=steps.filter(isFileChange).map(step=>({step,diff:resolveStepDiff(step)||step.diff}));
  return {
    count:new Set(changes.map(step=>step.file||step.diff.path)).size,
    added:changes.reduce((sum,step)=>sum+lineCount(step.diff.plus),0),
    removed:changes.reduce((sum,step)=>sum+lineCount(step.diff.minus),0)
  };
}
function isLiveTrace(message) {
  if(!message)return false;
  if(message.runStatus&&message.runStatus!=='running')return false;
  // runStatus 可能只在 run 结束时才补写；流式/重连回放中的消息本身就是运行中。
  if(message.streaming||message.runStatus==='running')return true;
  if(!busy||!activeRunMessage)return false;
  return message===activeRunMessage||Boolean(message.runId&&message.runId===activeRunMessage.runId);
}
function hasPublicReasoning(step) {
  return typeof step.reasoning==='string'&&Boolean(step.reasoning.trim());
}
function resetConversationOverrides(){
  traceOpenChoice.clear();
  cotOpenChoice.clear();
  turnFoldOpenChoice.clear();
}
function resolveTraceOpen(key,runId,live){
  const chosen=traceOpenChoice.get(key);
  if(chosen){
    if(String(chosen.runId||'')===String(runId||''))return Boolean(chosen.open);
    // 新一轮（或者重新进入同一 run 之外的时间点）不沿用上一轮的覆盖。
    traceOpenChoice.delete(key);
  }
  return Boolean(live);
}
function resolveCotOpen(step,live){
  if(!step)return false;
  const chosen=cotOpenChoice.get(step.id);
  if(typeof chosen==='boolean')return chosen;
  return Boolean(live&&step.active&&hasPublicReasoning(step));
}
function turnFoldKey(turn){
  return String(turn?.assistants?.[0]?.index??'0');
}
function turnFoldRunId(turn){
  const last=turn?.assistants?.[turn.assistants.length-1]?.message;
  return String(last?.runId||last?.id||'');
}
function resolveTurnProcessOpen(turn,live){
  if(live)return true;
  const key=turnFoldKey(turn),runId=turnFoldRunId(turn);
  const chosen=turnFoldOpenChoice.get(key);
  if(chosen){
    if(String(chosen.runId||'')===runId)return Boolean(chosen.open);
    turnFoldOpenChoice.delete(key);
  }
  return false;
}
function findReasoningStep(stepId){
  for(const turn of turnList()){
    for(const entry of turn.assistants){
      for(const step of (Array.isArray(entry.message.tools)?entry.message.tools:[])){
        if(step&&step.id===stepId)return {turn,message:entry.message,step};
      }
    }
  }
  return null;
}
function turnIsLive(turn){
  return (turn.assistants||[]).some(entry=>isLiveTrace(entry.message));
}
function reasonStepLive(found){
  return Boolean(found&&(turnIsLive(found.turn)||isLiveTrace(found.message)));
}
// 桥接层只读接口：用户收起/自动收起时不要把 reasoning delta 升级成整表渲染。
window.zdReasoningExpanded=function(stepId){
  const found=findReasoningStep(String(stepId||''));
  return Boolean(found&&resolveCotOpen(found.step,reasonStepLive(found)));
};
window.zdConversationRunStarted=function(){
  // 展开选择已按 run/消息隔离，run.started 不再全局清空旧过程的选择。
};
window.zdConversationResetOverrides=resetConversationOverrides;
// 给 api-bridge 提供可见会话判断，避免把事件/消息送到旧会话。
window.zdVisibleSession=function(){ return isHome?null:(typeof active==='string'&&active?active:null); };
window.zdSessionIsVisible=function(sid){ return Boolean(sid&&!isHome&&sid===active); };
let lastActiveSessionNotice='';
function notifyActiveSession(){
  const id=typeof active==='string'&&active?active:null;
  const detail={id,isHome:Boolean(isHome)};
  const sig=String(id||'')+'|'+(detail.isHome?1:0);
  if(sig===lastActiveSessionNotice)return;
  lastActiveSessionNotice=sig;
  try{document.dispatchEvent(new CustomEvent('budian:active-session',{detail}));}catch(e){}
}
function isNearScrollEnd(node,threshold=32) {
  return node.scrollHeight-node.clientHeight-node.scrollTop<=threshold;
}
// 2026-12-20 一键置底 + 自动跟随：用户停在底部时新内容自动跟随滚动；
// 手动向上翻阅后暂停跟随并显示「回到底部」按钮，点按立即回到最新内容。
const FEED_FOLLOW_THRESHOLD=48;
function updateScrollBottomButton(){
  const feed=$('feed'),button=$('scrollBottom');
  if(!feed||!button)return;
  const away=feed.scrollHeight-feed.clientHeight-feed.scrollTop;
  button.hidden=isHome||away<=FEED_FOLLOW_THRESHOLD;
}
function scrollFeedToBottom(){
  const feed=$('feed');
  if(!feed)return;
  feed.scrollTop=feed.scrollHeight;
  updateScrollBottomButton();
}
function renderRunTrace(message,key,extraLive=false) {
  const steps=Array.isArray(message.tools)?message.tools:[];
  if(!steps.length)return '';
  const previous=renderedTraceState.get(key);
  const live=Boolean(extraLive||isLiveTrace(message));
  const view=previous;
  const rows=steps.map((step,index)=>{
    if(step.type==='thinking'){
      const canExpand=hasPublicReasoning(step);
      // 自动展开当前思考，正文开始后因 active=false 自动收起；用户显式选择永远优先。
      const expanded=canExpand&&resolveCotOpen(step,live);
      const id=escapeHTML(step.id);
      const enterId=escapeHTML(String(step.id??('thinking-'+index)));
      const secondsText=step.seconds==null?'':' <span class="thinking-seconds" data-step="'+id+'">'+lineCount(step.seconds)+'</span> '+t('秒');
      const time='<span class="thinking-icon" aria-hidden="true">'+icon('brain')+'</span><span class="thinking-label">'+t(step.active?'思考中':'思考了')+'</span>'+secondsText;
      return '<div class="thinking-step '+(step.active?'is-active':'')+'" data-enter-id="'+enterId+'">'+(canExpand?
        '<button type="button" class="thinking-toggle" data-do="toggle-cot" data-value="'+id+'" aria-expanded="'+expanded+'" aria-label="'+t(expanded?'收起公开思考过程':'展开公开思考过程')+'">'+time+'<span class="thinking-chevron">'+icon('down')+'</span></button>':
        '<span class="thinking-time">'+time+'</span>')+
        (expanded?'<div class="public-reasoning trace-scroll" data-cot-placeholder data-reasoning-step="'+id+'" data-trace-scroll="reasoning" tabindex="0" aria-label="'+t('公开思考过程')+'">'+escapeHTML(step.reasoning)+'</div>':'')+'</div>';
    }
    const stepId=escapeHTML(step.id||('tool-'+index));
    const running=step.status==='running';
    const failed=step.status==='error'||step.status==='failed'||step.isError===true;
    const stopped=step.status==='stopped'||step.status==='cancelled';
    const status=failed?'失败':stopped?'已停止':running?(message.runStatus&&message.runStatus!=='running'?'未完成':'等待结果'):'完成';
    const iconName=step.kind==='shell'?'terminal':'file';
    const rawLabel=String(step.label||step.name||t('工具'));
    // 路径在末段目录处拆分：窄屏时只压缩前段，文件名始终可见（中段省略）。
    const label='<span class="trace-tool-label" title="'+escapeHTML(rawLabel)+'">'+toolLabelParts(rawLabel)+'</span>';
    const stepDiff=isFileChange(step)?(resolveStepDiff(step)||step.diff):null;
    const count=stepDiff?'<span class="diff-count">'+deltaMarkup(stepDiff)+'</span>':'';
    const duration=Number.isFinite(step.durationMs)?'<span class="trace-duration">'+formatToolDuration(step.durationMs)+'</span>':'';
    // 失败与停止是两种语义：失败用危险色，停止保持中性弱化，不再共用一种棕色。
    const statusClass=running&&live?'tool-running':failed?'tool-failed':stopped?'tool-stopped':'';
    const end='<span class="end trace-tool-status '+statusClass+'">'+(running&&live?'<span class="spinner" aria-hidden="true"></span>':'')+t(status)+'</span>';
    // 仅当前运行中的前台 shell 卡片提供「移至后台」；历史卡、后台工具和 demo 不显示。
    const shellAction=step.type==='tool'&&step.kind==='shell'&&step.callId&&shellCommand(step)
      ?renderShellBackground(step,{demo:Boolean(message.demo),live,running}):'';
    // 工具卡默认折叠：运行中也不自动展开，只有用户亲手打开过的才保持展开。
    return '<details class="tool-detail run-tool" data-step-id="'+stepId+'" data-enter-id="'+stepId+'" '+(view?.tools.has(step.id||('tool-'+index))?'open':'')+'><summary>'+icon('chevron')+icon(iconName)+label+count+'<span class="trace-tool-meta">'+duration+end+'</span></summary><div class="tool-info">'+renderToolDetails(step,status,message.demo,shellAction)+'</div></details>';
  }).join('');
  const {count,added,removed}=traceStats(steps);
  const thoughts=steps.filter(step=>step.type==='thinking');
  const reasoningTokens=Math.max(0,Number(message.reasoningTokens)||0);
  const summary=[];
  {
    const thought=thoughts.find(step=>step.active);
    const seconds=thought?'<span class="thinking-seconds" data-step="'+escapeHTML(thought.id)+'">'+lineCount(thought.seconds)+'</span>':String(thoughts.reduce((sum,step)=>sum+lineCount(step.seconds),0));
    if(live&&thought){
      // 运行中仍显示思考秒数（流式进度）；思考 token 统一并入状态行，不单独成泡。
      summary.push(t('思考中')+' '+seconds+' '+t('秒'));
    }else if(thoughts.length){
      summary.push(t('思考')+' '+seconds+' '+t('秒'));
    }
  }
  // 工具调用按类型聚合：写入/编辑、Shell、读取、搜索、其他。文件数与 +/− 只在右侧 stats 出现。
  const toolCounts={write:0,shell:0,read:0,search:0,tool:0};
  for(const step of steps){
    if(step.type!=='tool')continue;
    const raw=String(step.label||step.name||'');
    const kind=String(step.kind||'');
    if(kind==='modify'||kind==='write'||kind==='edit'||isFileChange(step))toolCounts.write++;
    else if(kind==='shell')toolCounts.shell++;
    else if(/搜索|检索|查找|search|grep|glob/i.test(raw))toolCounts.search++;
    else if(kind==='read')toolCounts.read++;
    else toolCounts.tool++;
  }
  if(toolCounts.write)summary.push(t('写入 {n} 次',{n:toolCounts.write}));
  if(toolCounts.shell)summary.push(t('Shell {n} 次',{n:toolCounts.shell}));
  if(toolCounts.read)summary.push(t('读取 {n} 次',{n:toolCounts.read}));
  if(toolCounts.search)summary.push(t('搜索 {n} 次',{n:toolCounts.search}));
  if(toolCounts.tool)summary.push(t('工具 {n} 次',{n:toolCounts.tool}));
  const stats=count?'<span class="run-trace-stats"><span>'+t('修改 {n} 个文件',{n:count})+'</span><span class="run-trace-delta"><b>+'+added+'</b><b>−'+removed+'</b></span></span>':'';
  // 与 ZCode 一致的单一状态行：状态 + 用时 + 思考 tokens + 步骤摘要，不再有独立的
  // “本轮进展”标题、下方 active-line 或“思考 N tokens”气泡。
  const statusText=live?t('工作中'):({completed:'已完成',cancelled:'已停止',failed:'运行失败',interrupted:'已中断'}[message.runStatus]||'');
  // 运行中显示实时用时（即使正在思考）；完成后显示本轮耗时，信息不再藏进统计面板。
  const elapsed=live&&runStartedAt?formatRunDuration(Date.now()-runStartedAt):(!live&&Number.isFinite(message.runDurationMs)?formatRunDuration(message.runDurationMs):'');
  const reasoningLabel=reasoningTokens>0?'<span class="run-trace-reasoning">'+t('思考 {n} tokens',{n:formatThoughtTokens(reasoningTokens)})+'</span>':'';
  const headingLive=statusText?'<span class="run-trace-state">'+(live?'<span class="budian" aria-hidden="true"></span>':'<span class="run-trace-dot" aria-hidden="true"></span>')+'<strong>'+statusText+'</strong>'+(elapsed?'<span class="run-trace-elapsed"'+(live?' id="runElapsed"':'')+'>'+elapsed+'</span>':'')+reasoningLabel+'</span>':'';
  // 运行中自动展开、完成/历史默认收起；用户显式覆盖保存在 traceOpenChoice。
  const traceOpen=resolveTraceOpen(key,message.runId,live);
  return '<details class="trace run-trace" data-trace-key="'+escapeHTML(key)+'" data-run-id="'+escapeHTML(String(message.runId||''))+'" data-trace-live="'+live+'" data-status="'+escapeHTML(message.runStatus||'')+'" '+(traceOpen?'open':'')+'><summary class="run-trace-heading">'+headingLive+'<span class="run-trace-overview"><span class="run-trace-icon" aria-hidden="true">'+icon('spark')+'</span><span class="run-trace-overview-text">'+summary.join(' · ')+'</span></span>'+stats+'<span class="run-trace-chevron">'+icon('chevron')+'</span></summary><div class="run-trace-steps" data-trace-scroll="steps">'+rows+'</div></details>';
}
function formatToolDuration(ms) {
  if(typeof budianLang==='function'&&budianLang()==='en') {
    if(ms===0)return '0 ms';
    if(ms<1000)return ms+' ms';
    return formatRunDuration(ms);
  }
  if(ms===0)return '0 毫秒';
  if(ms<1000)return ms+' 毫秒';
  return formatRunDuration(ms);
}
// 工具标签里出现路径时，把最后一段（文件名）单独保留，前段可省略号截断。
function toolLabelParts(text) {
  const value=String(text||'').trim();
  const slash=Math.max(value.lastIndexOf('/'),value.lastIndexOf('\\'));
  const tail=slash>0?value.slice(slash+1):'';
  // 只有“最后一段确实是文件名”时才做中段省略；长命令（tail 里还有空格/参数）
  // 保持从命令开头截断，否则窄屏只剩参数尾部，读不出跑的是什么。
  if(slash>0&&tail&&!/\s/.test(tail)){
    return '<span class="trace-label-lead">'+escapeHTML(value.slice(0,slash+1))+'</span><span class="trace-label-tail">'+escapeHTML(value.slice(slash+1))+'</span>';
  }
  return '<span class="trace-label-lead">'+escapeHTML(value)+'</span>';
}
function traceCode(text,label) {
  return '<pre class="code trace-scroll trace-output" data-trace-scroll="'+label+'" tabindex="0" aria-label="'+label+'">'+escapeHTML(text)+'</pre>';
}
function renderToolDetails(step,status,demo,shellAction) {
  const change=isFileChange(step);
  const diff=change?renderFileDiff(step.file||step.diff.path,'conversation',resolveStepDiff(step)||step.diff,demo?'':step.id):'';
  const commandText=shellCommand(step);
  const command=commandText?'<div class="trace-field"><span>'+t('命令')+'</span>'+traceCode(commandText,t('命令'))+'</div>':'';
  const output=typeof step.shellOutput==='string'?step.shellOutput:step.output;
  const shellMeta=[step.shellStatus,Number.isInteger(step.exitCode)?t('退出码 {n}',{n:step.exitCode}):''].filter(Boolean).join(' · ');
  const metadata=shellMeta?'<div class="trace-field"><span>'+escapeHTML(shellMeta)+'</span></div>':'';
  const outputLabel=step.kind==='shell'?t('输出'):t('工具结果');
  const outputView=typeof output==='string'?(output?traceCode(output,outputLabel):'<p class="quiet">'+t('没有输出')+'</p>'):'';
  return diff+command+(shellAction||'')+metadata+(outputView?'<div class="trace-field"><span>'+outputLabel+'</span>'+outputView+'</div>':'')||
    '<p class="trace-no-detail">'+(status==='等待结果'?t('等待工具结果'):status==='未完成'?t('工具未完成'):t('未收到工具详情'))+'</p>';
}
function renderFileDiff(name,origin='conversation',file=files[name],stepId='') {
  if(!file)return '';
  let oldLine=1,newLine=1;
  const patch=typeof file.patch==='string';
  const lines=patch?file.patch.split('\n'):(file.lines||[]);
  let inHunk=!patch;
  const rows=lines.map(line=>{
    if(patch){
      const header=line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
      if(header){
        inHunk=true;oldLine=Number(header[1]);newLine=Number(header[2]);return '';
      }
      if(!inHunk||!/^[-+ ]/.test(line))return '';
    }
    const kind=line.startsWith('+')?'add':line.startsWith('-')?'del':'context';
    const content=kind==='context'&&!patch?line:line.slice(1);
    const oldNumber=kind==='add'?'':oldLine++;
    const newNumber=kind==='del'?'':newLine++;
    return '<div class="diff-row '+kind+'"><span class="diff-line-number">'+(oldNumber||'')+'</span><span class="diff-line-number">'+(newNumber||'')+'</span><span class="diff-sign" aria-hidden="true">'+(kind==='add'?'+':kind==='del'?'−':'')+'</span><code>'+escapeHTML(content||' ')+'</code></div>';
  }).join('');
  const safeName=escapeHTML(name);
  const opener=origin==='sidebar'?'<strong>'+safeName+'</strong>':'<button type="button" data-do="'+(stepId?'open-trace-diff':'open-side-diff')+'" data-value="'+escapeHTML(stepId||name)+'" aria-label="'+t('在右侧打开 {name} 差异',{name:safeName})+'">'+safeName+'</button>';
  return '<div class="diff-panel '+(origin==='sidebar'?'sidebar-diff':'inline-diff')+'" data-file-panel="'+safeName+'"><div class="diff-toolbar"><div class="diff-file-title"><span class="diff-file-mark">'+icon('file')+'</span><span>'+opener+'<small>'+escapeHTML(file.absolutePath||file.path||name)+'</small></span></div><div class="diff-total">'+deltaMarkup(file)+'</div></div>'+
    (rows?'<div class="diff-code trace-scroll" data-trace-scroll="diff" role="region" tabindex="0" aria-label="'+t('{name} 差异',{name:safeName})+'">'+rows+'</div>':'<p class="trace-no-detail">'+(patch&&!file.patch?t('内容未发生变化'):t('未收到差异内容'))+'</p>')+'</div>';
}
function traceScrollKey(node) {
  const parent=node.closest('[data-step-id]');
  return (parent?.dataset.stepId||node.dataset.reasoningStep||'')+'|'+node.dataset.traceScroll;
}
function readTraceView(conversation) {
  return new Map([...conversation.querySelectorAll('[data-trace-key]')].map(trace=>[
    trace.dataset.traceKey,{
      tools:new Set([...trace.querySelectorAll('.run-tool[open]')].map(tool=>tool.dataset.stepId)),
      scroll:new Map([...trace.querySelectorAll('[data-trace-scroll]')].map(node=>[
        traceScrollKey(node),{top:node.scrollTop,left:node.scrollLeft,follow:node.hasAttribute('data-cot-placeholder')&&node.clientHeight>0&&isNearScrollEnd(node,12)}
      ]))
    }
  ]));
}
function restoreTraceView(conversation) {
  // 这里只恢复滚动位置与详情展开，不参与 trace/思考的开合判定。
  for(const trace of conversation.querySelectorAll('[data-trace-key]')){
    const view=renderedTraceState.get(trace.dataset.traceKey);
    if(!view)continue;
    for(const node of trace.querySelectorAll('[data-trace-scroll]')){
      const scroll=view.scroll.get(traceScrollKey(node));
      if(!scroll)continue;
      node.scrollTop=scroll.follow?node.scrollHeight:scroll.top;
      node.scrollLeft=scroll.left;
    }
  }
}
function renderRunStatus(message) {
  if(busy&&message===activeRunMessage&&runStartedAt){
    return '<div class="active-line" role="status"><span class="budian" aria-hidden="true"></span><strong>'+t('工作中')+'</strong><span id="runElapsed">'+formatRunDuration(Date.now()-runStartedAt)+'</span></div>';
  }
  if(!message.runStatus||message.runStatus==='running'||!Number.isFinite(message.runDurationMs))return '';
  const status={completed:'已完成',cancelled:'已停止',failed:'运行失败',interrupted:'已中断'}[message.runStatus];
  return status?'<div class="active-line run-finished"><span class="budian" aria-hidden="true"></span><strong>'+t(status)+'</strong><span>'+formatRunDuration(message.runDurationMs)+'</span></div>':'';
}
function traceFocusKey(node) {
  const trace=node?.closest('[data-trace-key]');
  if(!trace)return '';
  const tool=node.closest('[data-step-id]');
  return JSON.stringify([trace.dataset.traceKey,tool?.dataset.stepId,node.tagName,node.dataset.do,node.dataset.value,node.dataset.traceScroll]);
}
// runtime 每个 step 会产生一条带 tools 的 assistant 消息；同一用户回合按 assistant
// 正文切成多段过程（见 assistantFlowState）：进行中的过程自动展开，被正文结束的过程
// 自动收起，用户手动开合由 traceOpenChoice 保持。
// 答案按空行切段，用可控段距代替 pre-wrap 的整行空白（行间距过大）。
/* budian-harness-VisualUI 可视化回答（budian 自有组件，展示类子集）：
   模型在回复中输出 ```budian-harness-VisualUI 围栏 JSON，前端渲染为原生卡片。
   防御性渲染：只取白名单字段，所有字符串经 escapeHTML，数字强转。 */
function vuiEscape(value){ return escapeHTML(String(value??'')); }
function vuiNum(value){ const n=Number(value); return Number.isFinite(n)?n:0; }
function vuiToneClass(tone){ return ['good','warn','bad'].includes(tone)?' tone-'+tone:''; }
function vuiRender(node){
  if(!node||typeof node!=='object'||typeof node.type!=='string')return '';
  switch(node.type){
    case 'stack': case 'row': {
      const kids=Array.isArray(node.children)?node.children.map(vuiRender).join(''):'';
      const title=typeof node.title==='string'?'<div class="vui-title">'+vuiEscape(node.title)+'</div>':'';
      return '<div class="vui-stack '+node.type+'">'+title+kids+'</div>';
    }
    case 'text':
      return '<div class="vui-text">'+vuiEscape(node.text)+'</div>';
    case 'metric':
      return '<div class="vui-metric'+vuiToneClass(node.tone)+'"><span class="vui-label">'+vuiEscape(node.label)+'</span><strong class="vui-value">'+vuiEscape(node.value)+'</strong>'+(node.caption?'<small>'+vuiEscape(node.caption)+'</small>':'')+'</div>';
    case 'callout':
      return '<div class="vui-callout'+vuiToneClass(node.tone)+'">'+vuiEscape(node.text)+'</div>';
    case 'steps': {
      const items=Array.isArray(node.items)?node.items:[];
      return '<div class="vui-steps">'+items.map(item=>{
        if(!item||typeof item!=='object')return '';
        const st=['done','current','todo','failed'].includes(item.status)?item.status:'todo';
        return '<div class="vui-step is-'+st+'"><span class="vui-step-dot"></span><div><strong>'+vuiEscape(item.label)+'</strong>'+(item.detail?'<small>'+vuiEscape(item.detail)+'</small>':'')+'</div></div>';
      }).join('')+'</div>';
    }
    case 'compare': {
      const items=Array.isArray(node.items)?node.items:[];
      return '<div class="vui-compare">'+items.map(item=>{
        if(!item||typeof item!=='object')return '';
        const rows=Array.isArray(item.rows)?item.rows:[];
        return '<div class="vui-compare-item"><div class="vui-compare-head"><strong>'+vuiEscape(item.title)+'</strong>'+(item.badge?'<span class="vui-badge">'+vuiEscape(item.badge)+'</span>':'')+'</div>'
          +rows.map(row=>Array.isArray(row)&&row.length>=2?'<div class="vui-compare-row"><span>'+vuiEscape(row[0])+'</span><b>'+vuiEscape(row[1])+'</b></div>':'').join('')+'</div>';
      }).join('')+'</div>';
    }
    case 'chart': {
      const cats=Array.isArray(node.categories)?node.categories.map(vuiEscape):[];
      const kind=['bar','hbar','line','donut'].includes(node.kind)?node.kind:'bar';
      const series=Array.isArray(node.series)&&node.series.length?node.series:[{values:cats.map(()=>0)}];
      if(kind==='donut'){
        const vals=series[0]&&Array.isArray(series[0].values)?series[0].values.map(vuiNum):[];
        const total=vals.reduce((a,b)=>a+b,0)||1;
        let acc=0;const segs=vals.map(v=>{const from=acc/total*100;acc+=v;return vuiEscape((v/total*100).toFixed(1))+'% '+from.toFixed(1)+'%';});
        const colors=['var(--accent)','#48b478','#e0a13c','#c75d63','#7a6fd0','#4aa3c0'];
        const gradient=segs.map((seg,i)=>colors[i%colors.length]+' '+seg).join(',');
        return '<div class="vui-chart vui-donut"><div class="vui-donut-ring" style="background:conic-gradient('+gradient+')"><span>'+vuiEscape((total?Math.round(vals.reduce((a,b)=>a+b,0)):0))+'</span></div>'
          +'<div class="vui-legend">'+cats.map((c,i)=>'<span><i style="background:'+(colors[i%colors.length])+'"></i>'+c+' <b>'+vuiNum(vals[i])+'</b></span>').join('')+'</div>'
          +(node.caption?'<small class="vui-caption">'+vuiEscape(node.caption)+'</small>':'')+'</div>';
      }
      if(kind==='line'){
        const vals=series[0]&&Array.isArray(series[0].values)?series[0].values.map(vuiNum):[];
        const max=Math.max(1,...vals),min=Math.min(...vals,0);
        const points=vals.map((v,i)=>((i/Math.max(1,vals.length-1))*100).toFixed(2)+','+(100-((v-min)/Math.max(1e-9,max-min))*100).toFixed(2)).join(' ');
        return '<div class="vui-chart vui-line"><svg viewBox="0 0 100 100" preserveAspectRatio="none"><polyline points="'+points+'" fill="none" stroke="var(--accent)" stroke-width="2.5" vector-effect="non-scaling-stroke"/></svg>'
          +'<div class="vui-axis">'+cats.map(c=>'<span>'+c+'</span>').join('')+'</div>'
          +(node.caption?'<small class="vui-caption">'+vuiEscape(node.caption)+'</small>':'')+'</div>';
      }
      const vals=series[0]&&Array.isArray(series[0].values)?series[0].values.map(vuiNum):[];
      const max=Math.max(1,...vals);
      return '<div class="vui-chart vui-'+kind+'">'+cats.map((c,i)=>{
        const pct=(vals[i]/max*100).toFixed(1);
        return '<div class="vui-bar-col"><div class="vui-bar-track"><div class="vui-bar-fill" style="'+(kind==='bar'?'height:':'width:')+pct+'%"></div></div><span>'+c+'</span><b>'+vuiEscape(vals[i])+(node.unit?vuiEscape(node.unit):'')+'</b></div>';
      }).join('')+(node.caption?'<small class="vui-caption">'+vuiEscape(node.caption)+'</small>':'')+'</div>';
    }
    default: return '';
  }
}
function vuiUiBlock(jsonText){
  try{
    const spec=JSON.parse(jsonText);
    const html=typeof spec==='object'?vuiRender(spec):'';
    return html?'<div class="vui-root">'+html+'</div>':'';
  }catch(_){ return ''; }
}

// 微型 Markdown 渲染（模型回复常见子集，先转义再插标签，无第三方依赖）：
// 围栏代码块 / 行内 code / 粗斜体 / 标题 / 列表 / 引用 / 表格 / 链接 / 图片 / @文件。
// 图片只允许 http(s) 与同源 /api/files，避免 javascript: 等协议进入 DOM。
function mdSafeImageUrl(url){
  const value=String(url||'').trim();
  if(/^https?:\/\//i.test(value))return value;
  if(/^\/api\/files(?:\?|$)/.test(value))return value;
  return '';
}
function mdStrHash(value){
  const text=String(value??'');
  let hash=2166136261;
  for(let i=0;i<text.length;i+=1){
    hash^=text.charCodeAt(i);
    hash=Math.imul(hash,16777619);
  }
  return (hash>>>0).toString(36);
}
function mdInline(text){
  const codes=[];
  const images=[];
  const links=[];
  let raw=String(text??'');
  raw=raw.replace(/`([^`\n]+)`/g,(m,code)=>{codes.push(code);return '\u0000C'+(codes.length-1)+'\u0000';});
  let out=escapeHTML(raw);
  const restoreCode=(value,forAttribute)=>String(value).replace(/\u0000C(\d+)\u0000/g,(m,i)=>{
    const code=escapeHTML(codes[Number(i)]);
    return forAttribute?code:'<code class="md-code-inline">'+code+'</code>';
  });
  out=out.replace(/!\[([^\]\n]*)\]\(([^)\s]+)\)/g,(m,alt,url)=>{
    const safe=mdSafeImageUrl(url.replace(/&amp;/g,'&'));
    if(!safe)return m;
    const altText=restoreCode(alt||escapeHTML(t('图片')),true);
    images.push('<button type="button" class="answer-image-button" data-do="user-image" data-value="'+escapeHTML(safe)+'" data-image-name="'+altText+'" aria-label="'+escapeHTML(t('预览图片 {name}',{name:altText.replace(/&amp;/g,'&')}))+'"><img class="answer-image" src="'+escapeHTML(safe)+'" alt="'+altText+'" loading="lazy" decoding="async"></button>');
    return '\u0000I'+(images.length-1)+'\u0000';
  });
  out=out.replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g,(m,label,url)=>{
    const safe=url.replace(/&amp;/g,'&');
    if(!/^https?:\/\//i.test(safe))return m;
    // 链接文字里可能嵌着先一步替换掉的图片占位符（[![alt](img)](href)）：
    // 先恢复图片，否则占位符会随链接字符串滞留在正文里。
    links.push('<a href="'+escapeHTML(safe)+'" target="_blank" rel="noopener noreferrer">'+
      restoreCode(label,false).replace(/\u0000I(\d+)\u0000/g,(m,i)=>images[Number(i)])+'</a>');
    return '\u0000L'+(links.length-1)+'\u0000';
  });
  out=out.replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')
         .replace(/(^|[^*])\*([^*\n]+)\*(?![*])/g,'$1<em>$2</em>');
  out=restoreCode(out,false);
  out=out.replace(/\u0000I(\d+)\u0000/g,(m,i)=>images[Number(i)]);
  out=out.replace(/\u0000L(\d+)\u0000/g,(m,i)=>links[Number(i)]);
  return out;
}
// 表格：GFM 管道表。分隔行（| --- | :--: |）决定是不是表格，避免把普通竖线文字误判。
function mdTableCells(line){
  const body=String(line).trim().replace(/^\|/,'').replace(/\|$/,'');
  return body.split('|').map(cell=>cell.trim());
}
function mdTableSeparator(line){
  if(!String(line).includes('-'))return false;
  const cells=mdTableCells(line);
  return cells.length>0&&cells.every(cell=>/^:?-{2,}:?$/.test(cell));
}
function mdTableMarkup(header,rows,index,sig){
  // .answer 是 pre-wrap：标签之间不能留空白或换行，否则表格里会冒出空隙。
  const head='<thead><tr>'+header.map(cell=>'<th>'+mdInline(cell)+'</th>').join('')+'</tr></thead>';
  const body=rows.length?'<tbody>'+rows.map(row=>'<tr>'+header.map((_,i)=>'<td>'+mdInline(row[i]===undefined?'':row[i])+'</td>').join('')+'</tr>').join('')+'</tbody>':'';
  const attrs=index===undefined?'':' data-md-index="'+index+'" data-md-type="table" data-md-sig="'+sig+'"';
  return '<div class="md-table-wrap"'+attrs+'><table>'+head+body+'</table></div>';
}
// 块级解析：每一项都有稳定的 index/type/sig，流式更新时只替换变化块。
function mdBlocks(raw){
  const blocks=[];
  const lines=String(raw??'').replace(/\r\n?/g,'\n').split('\n');
  let i=0;
  const buffer=[];
  const lineHtml=list=>list.map((line,index)=>(index?'<br>':'')+mdInline(line)).join('');
  const addParagraph=()=>{
    if(!buffer.length)return;
    const index=blocks.length,content=lineHtml(buffer),sig=mdStrHash('paragraph|'+content);
    blocks.push({type:'paragraph',html:'<p class="answer-p" data-md-index="'+index+'" data-md-type="paragraph" data-md-sig="'+sig+'">'+content+'</p>',sig});
    buffer.length=0;
  };
  while(i<lines.length){
    const line=lines[i];
    const fence=line.match(/^\s*(`{3,}|~{3,})\s*([\w-]*)\s*$/);
    if(fence){
      addParagraph();
      const marker=fence[1][0],length=fence[1].length,lang=fence[2]||'';
      const close=new RegExp('^\\s*'+marker+'{'+length+',}\\s*$');
      const code=[];i+=1;
      while(i<lines.length&&!close.test(lines[i])){code.push(lines[i]);i+=1;}
      if(i<lines.length)i+=1;
      const codeText=code.join('\n'),index=blocks.length;
      if(lang.toLowerCase()==='budian-harness-visualui'){
        const card=vuiUiBlock(codeText);
        if(card){
          const html=card.replace('<div class="vui-root">','<div class="vui-root" data-md-index="'+index+'" data-md-type="vui" data-md-sig="'+mdStrHash('vui|'+codeText)+'">');
          blocks.push({type:'vui',html,sig:mdStrHash('vui|'+codeText)});
          continue;
        }
      }
      const sig=mdStrHash('code|'+lang+'|'+codeText);
      blocks.push({type:'code',html:codeBlockMarkup(lang,codeText,index,sig),sig});
      continue;
    }
    if(/^\s*$/.test(line)){addParagraph();i+=1;continue;}
    const heading=line.match(/^(#{1,6})\s+(.*)$/);
    if(heading){
      addParagraph();
      const level=heading[1].length,index=blocks.length,inner=mdInline(heading[2]),sig=mdStrHash('heading|'+level+'|'+inner);
      blocks.push({type:'heading',html:'<h'+level+' class="md-h md-h'+level+'" data-md-index="'+index+'" data-md-type="heading" data-md-sig="'+sig+'">'+inner+'</h'+level+'>',sig});
      i+=1;continue;
    }
    if(/^\s*\|/.test(line)&&i+1<lines.length&&mdTableSeparator(lines[i+1])){
      addParagraph();
      const header=mdTableCells(line),rows=[];
      let j=i+2;
      for(;j<lines.length;j+=1){
        if(!/^\s*\|/.test(lines[j]))break;
        rows.push(mdTableCells(lines[j]));
      }
      const index=blocks.length,sig=mdStrHash('table|'+header.join('|')+'|'+rows.map(row=>row.join('|')).join('|'));
      blocks.push({type:'table',html:mdTableMarkup(header,rows,index,sig),sig});
      i=j;continue;
    }
    if(/^\s*>\s?/.test(line)){
      addParagraph();
      const quote=[];let j=i;
      while(j<lines.length&&/^\s*>\s?/.test(lines[j])){quote.push(lines[j].replace(/^\s*>\s?/,''));j+=1;}
      const index=blocks.length,inner=quote.map(row=>'<p>'+(row.trim()?mdInline(row):'')+'</p>').join('');
      const sig=mdStrHash('quote|'+quote.join('\n'));
      blocks.push({type:'quote',html:'<blockquote class="md-quote" data-md-index="'+index+'" data-md-type="quote" data-md-sig="'+sig+'">'+inner+'</blockquote>',sig});
      i=j;continue;
    }
    if(/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)){
      addParagraph();
      const index=blocks.length,sig=mdStrHash('rule|'+line);
      blocks.push({type:'rule',html:'<hr class="md-hr" data-md-index="'+index+'" data-md-type="rule" data-md-sig="'+sig+'">',sig});
      i+=1;continue;
    }
    const bullet=line.match(/^\s*[-*+]\s+(.*)$/);
    const ordered=line.match(/^\s*(\d+)[.、)]\s+(.*)$/);
    if(bullet||ordered){
      addParagraph();
      const isOrdered=Boolean(ordered),items=[];
      let j=i,start=1;
      while(j<lines.length){
        const match=isOrdered?lines[j].match(/^\s*(\d+)[.、)]\s+(.*)$/):lines[j].match(/^\s*[-*+]\s+(.*)$/);
        if(!match)break;
        if(isOrdered&&items.length===0)start=Number(match[1]);
        items.push(isOrdered?match[2]:match[1]);j+=1;
      }
      const index=blocks.length,tag=isOrdered?'ol':'ul';
      const startAttr=isOrdered&&start!==1?' start="'+start+'"':'';
      const sig=mdStrHash('list|'+tag+'|'+start+'|'+items.join('\n'));
      blocks.push({type:'list',html:'<'+tag+' class="md-list"'+startAttr+' data-md-index="'+index+'" data-md-type="list" data-md-sig="'+sig+'">'+items.map(item=>'<li>'+mdInline(item)+'</li>').join('')+'</'+tag+'>',sig});
      i=j;continue;
    }
    buffer.push(line);i+=1;
  }
  addParagraph();
  return blocks.map(block=>({...block,block:true}));
}
// 代码块：语言标签 + 一键复制。语言未知时左侧显示 text，不假装是某种语言。
function codeBlockMarkup(lang, code, index, sig){
  const raw=String(lang||'').toLowerCase();
  const label=raw?escapeHTML(raw):'text';
  const attrs=index===undefined?'':' data-md-index="'+index+'" data-md-type="code" data-md-sig="'+sig+'"';
  return '<div class="md-code-wrap"'+attrs+'>'+
    '<div class="md-code-head"><span class="md-code-lang">'+label+'</span>'+
    '<button type="button" class="md-code-copy" data-do="copy-code" aria-label="'+escapeHTML(t('复制代码'))+'" aria-live="polite">'+escapeHTML(t('复制'))+'</button></div>'+
    '<pre class="code md-code'+(raw?' lang-'+escapeHTML(raw):'')+'">'+escapeHTML(code)+'</pre></div>';
}
function answerInnerHTML(text){
  return mdBlocks(text).map(block=>block.html).join('');
}
const ENTER_ANIMATION_CLASS='is-enter';
const ENTER_ANIMATION_CLEANUP_MS=320;
let enterMotionSuppressed=false;
function enterMotionAllowed(){
  if(enterMotionSuppressed)return false;
  if(window.__budianApiBridgeDebug?.state?.replaying)return false;
  return !(typeof matchMedia==='function'&&matchMedia('(prefers-reduced-motion: reduce)').matches);
}
function markEntering(node){
  if(!node||!node.classList||node.classList.contains(ENTER_ANIMATION_CLASS)||!enterMotionAllowed())return;
  node.classList.add(ENTER_ANIMATION_CLASS);
  setTimeout(()=>node.classList.remove(ENTER_ANIMATION_CLASS),ENTER_ANIMATION_CLEANUP_MS);
}
function markAnswerEntering(answer){
  if(!answer)return;
  for(const child of answer.children)if(child.nodeType===1&&child.hasAttribute('data-md-index'))markEntering(child);
}
function markAssistantEntering(root){
  if(!root)return;
  for(const node of root.querySelectorAll('.run-tool, .thinking-step'))markEntering(node);
  for(const answer of root.querySelectorAll('.answer'))markAnswerEntering(answer);
}
function markTraceEntering(wrapper,previousIds){
  if(!wrapper||!previousIds)return;
  for(const node of wrapper.querySelectorAll('[data-enter-id]')){
    if(!previousIds.has(node.getAttribute('data-enter-id')))markEntering(node);
  }
}
// 只替换变化的块：已闭合段落/代码块保持原 DOM，answer 根节点始终不重建。
function updateAnswerElement(answer,text){
  if(!answer)return false;
  const raw=String(text??'');
  if(answer.__zdAnswerText===raw)return false;
  const blocks=mdBlocks(raw);
  const existing=[...answer.children].filter(node=>node.nodeType===1&&node.hasAttribute('data-md-index'));
  const byIndex=new Map(existing.map(node=>[node.dataset.mdIndex,node]));
  const freshNodes=[];
  const nextNodes=blocks.map((block,index)=>{
    const old=byIndex.get(String(index));
    if(old&&old.dataset.mdType===block.type&&old.dataset.mdSig===block.sig){
      byIndex.delete(String(index));
      return old;
    }
    const next=nodeFromHtml(block.html);
    if(!old)freshNodes.push(next);
    if(old){
      old.replaceWith(next);
      byIndex.delete(String(index));
    }
    return next;
  });
  for(const node of byIndex.values())node.remove();
  for(const node of[...answer.children])if(node.nodeType===1&&node.hasAttribute('data-md-index')&&!nextNodes.includes(node))node.remove();
  for(let i=0;i<nextNodes.length;i+=1){
    const node=nextNodes[i];
    const current=[...answer.children].filter(child=>child.nodeType===1&&child.hasAttribute('data-md-index'))[i];
    if(current!==node)answer.insertBefore(node,current||null);
  }
  for(const node of freshNodes)markEntering(node);
  answer.__zdAnswerText=raw;
  return true;
}
function zdUpdateAnswerContent(message){
  if(!message)return false;
  const id=message.id==null?'':String(message.id);
  const answers=[...document.querySelectorAll('#conversation .answer')];
  const answer=(id&&answers.find(node=>node.dataset.msgId===id))||(message.index!=null?answers.find(node=>node.closest('.turn')?.id==='msg'+message.index):null)||null;
  if(!answer)return false;
  updateAnswerElement(answer,message.text);
  if(message.streaming)answer.setAttribute('data-stream-answer','true');
  else answer.removeAttribute('data-stream-answer');
  return true;
}
window.zdUpdateAnswerContent=zdUpdateAnswerContent;
window.zdUpdateAnswerElement=updateAnswerElement;
// 单轮思考 token：优先消息自身字段，其次 usage（老事件/中断）。
function messageReasoningTokens(message){
  const direct=Number(message&&message.reasoning_tokens);
  if(Number.isFinite(direct)&&direct>0)return direct;
  const usage=message&&message.usage;
  if(!usage||typeof usage!=='object')return 0;
  const nested=usage.completion_tokens_details;
  const value=Number((nested&&nested.reasoning_tokens)??usage.reasoning_tokens);
  return Number.isFinite(value)&&value>0?value:0;
}
// 供应商因 max_tokens/内容策略提前结束：给出可见提示，避免半截答案被当成正常完成。
function finishReasonNote(reason){
  const value=String(reason||'').toLowerCase();
  if(!value)return '';
  if(value==='length'||value==='max_tokens'||value==='max_output_tokens'){
    return '<div class="answer-note"><span class="answer-note-icon">'+icon('warn')+'</span><span>'+escapeHTML(t('输出达到长度上限被截断；回复「继续」可以让它接着写。'))+'</span></div>';
  }
  if(value==='content_filter'||value==='content-filter'){
    return '<div class="answer-note"><span class="answer-note-icon">'+icon('warn')+'</span><span>'+escapeHTML(t('输出被供应商的内容策略中断。'))+'</span></div>';
  }
  return '';
}
function answerMarkup(text,streaming,messageId){
  // 必须是 div：回答里会出现 <pre> / VisualUI <div> 等块级内容；用 <p> 会被 HTML
  // 解析器提前闭合，后续 Markdown 与行内代码落到 .answer 之外，既丢样式又横向溢出。
  // data-msg-id 供流式渲染直接定位节点（一条 turn 里有多个 assistant 时 index 对不上）。
  const mark=messageId?' data-msg-id="'+escapeHTML(String(messageId))+'"':'';
  return '<div class="answer zd-answer"'+(streaming?' data-stream-answer="true"':'')+mark+'>'+answerInnerHTML(text)+'</div>';
}
window.answerInnerHTML=answerInnerHTML;
// 用户消息时间戳：今天只显示时分，跨天补日期，跨年补年份；无效时间返回空串。
// 服务端事件没有 ts 时优雅退化为只显示“你”，不伪造时间。
function formatTurnTime(value){
  if(value===undefined||value===null||value==='')return '';
  const date=value instanceof Date?value:new Date(value);
  if(!Number.isFinite(date.getTime()))return '';
  const now=new Date(),pad=n=>String(n).padStart(2,'0');
  const hm=pad(date.getHours())+':'+pad(date.getMinutes());
  if(date.toDateString()===now.toDateString())return t('今天')+' '+hm;
  const monthDay=pad(date.getMonth()+1)+'-'+pad(date.getDate());
  if(date.getFullYear()===now.getFullYear())return monthDay+' '+hm;
  return date.getFullYear()+'-'+monthDay+' '+hm;
}
function formatFileSize(bytes){
  const value=Number(bytes);
  if(!Number.isFinite(value)||value<0)return '';
  if(value<1024)return value+' B';
  if(value<1024*1024)return (value/1024).toFixed(value<10240?1:0)+' KB';
  if(value<1024*1024*1024)return (value/1048576).toFixed(1)+' MB';
  return (value/1073741824).toFixed(1)+' GB';
}
// 交付物卡片：只渲染本会话登记过的文件，可拉起默认应用或在访达/文件管理器中显示。
function isMacPlatform(){
  try{
    const platform=(navigator.userAgentData&&navigator.userAgentData.platform)||navigator.platform||'';
    return /mac/i.test(String(platform));
  }catch(_){return false;}
}
function deliverableCards(items,sessionId){
  if(!Array.isArray(items)||!items.length||!sessionId)return '';
  const rows=items.map(item=>{
    if(!item||typeof item.id!=='string')return '';
    const name=String(item.title||item.name||'');
    const itemId=escapeHTML(item.id);
    const size=formatFileSize(item.size);
    const desc=typeof item.description==='string'&&item.description?item.description:'';
    const revealLabel=isMacPlatform()?'在访达中显示':'在文件管理器中显示';
    return '<div class="deliverable-card" data-deliverable-id="'+itemId+'">'
      +'<span class="deliverable-icon" aria-hidden="true">'+icon('file')+'</span>'
      +'<span class="deliverable-text"><span class="deliverable-name">'+escapeHTML(name)+'</span>'
      +'<span class="deliverable-meta">'+escapeHTML(size)+(desc?' · '+escapeHTML(desc):'')+'</span></span>'
      +'<span class="deliverable-actions">'
      +'<button type="button" class="deliverable-action" data-do="deliverable-open" data-value="'+itemId+'" aria-label="'+escapeHTML(t('打开 {name}',{name:name}))+'" title="'+escapeHTML(t('打开 {name}',{name:name}))+'">'+t('打开')+'</button>'
      +'<button type="button" class="deliverable-action" data-do="deliverable-reveal" data-value="'+itemId+'" aria-label="'+escapeHTML(t('显示 {name}',{name:name}))+'" title="'+escapeHTML(t('显示 {name}',{name:name}))+'">'+escapeHTML(t(revealLabel))+'</button>'
      +'</span></div>';
  }).join('');
  return rows?'<div class="deliverable-cards" role="group" aria-label="'+escapeHTML(t('交付文件'))+'">'+rows+'</div>':'';
}
async function deliverableFileAction(itemId,action){
  const session=typeof current==='function'?current():null;
  const sessionId=session&&session.id;
  if(!sessionId||!itemId)return;
  const kind=action==='reveal'?'reveal':'open';
  try{
    const res=await fetch('/api/sessions/'+encodeURIComponent(sessionId)+'/deliverables/'+encodeURIComponent(itemId)+'/'+kind,{
      method:'POST',
      headers:apiFetchHeaders({Accept:'application/json'}),
    });
    const payload=await res.json().catch(()=>({}));
    if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
    toast(isMacPlatform()&&kind==='reveal'?t('已在访达中显示'):t(kind==='open'?'已打开':'已在文件管理器中显示'),{kind:'success'});
  }catch(err){
    toast(t('操作失败：{detail}',{detail:String(err&&err.message||err)}));
  }
}
function turnList(){
  const messages=current().messages||[];
  const turns=[];
  messages.forEach((message,index)=>{
    if(message.role==='user'||!turns.length)turns.push({user:message.role==='user'?message:null,userIndex:index,assistants:[]});
    if(message.role!=='user')turns.at(-1).assistants.push({message,index});
  });
  return turns;
}
// 一个 turn 拆成「用户段 / 助手段」两个顶层节点。增量渲染按段缓存签名：
// 重放时前面所有段都没变，只 append 新段、只替换正在流式的最后一段。
function turnUserKind(user){
  if(!user)return '';
  if(user.compaction)return 'compaction';
  if(user.commandResult)return 'command';
  if(user.synthetic||user.injection)return 'note';
  return 'user';
}
function copyActionButton(action,turnIndex,label){
  const safe=escapeHTML(label);
  return '<button type="button" class="zd-action copy-action" data-do="'+action+'" data-copy-turn="'+turnIndex+'" data-copy-label="'+safe+'" aria-label="'+safe+'" title="'+safe+'">'+icon('copy')+'<span class="sr-only">'+safe+'</span></button>';
}
function copyFeedbackMarkup(){
  return '<span class="zd-action-feedback sr-only" role="status" aria-live="polite"></span>';
}
function userSlotInnerHtml(turn){
  const user=turn.user,text=String(user.text??'');
  const meta='<span class="turn-meta sr-only">'+escapeHTML(t('你'))+(formatTurnTime(user.ts)?' '+escapeHTML(formatTurnTime(user.ts)):'')+'</span>';
  const media=userImagesMarkup(user.images);
  const bubble=text?'<div class="user-message" title="'+escapeHTML(formatTurnTime(user.ts)||t('你'))+'">'+escapeHTML(text)+'</div>':'';
  const files=userFileReferencesMarkup(user.references);
  const actions='<div class="user-actions">'+copyActionButton('copy-user',turn.userIndex,t('复制'))+copyFeedbackMarkup()+'</div>';
  return meta+'<div class="user-media">'+media+'</div>'+(bubble?bubble:'')+files+actions;
}
function turnUserMarkup(turn){
  if(!turn.user)return '';
  const kind=turnUserKind(turn.user);
  if(kind==='compaction'){
    const running=turn.user.compaction==='running';
    return '<div class="turn compaction-turn" id="msg'+turn.userIndex+'" data-turn-kind="compaction" data-compaction="'+escapeHTML(turn.user.compaction)+'">'+
      '<div class="compaction-marker'+(running?' is-running':'')+'"'+(running?' role="status" aria-live="polite"':'')+'>'+
        (running?'<span class="compaction-spinner" aria-hidden="true"></span>':'')+
        '<span>'+escapeHTML((running?t('正在压缩上下文'):t('已压缩上下文'))+(running?'…':''))+'</span>'+
      '</div></div>';
  }
  if(kind==='command'){
    const commandIcon=turn.user.commandResult==='model'?'spark':turn.user.commandResult==='context'?'clock':'terminal';
    // 命令回显（/model、/context 这类只有命令本身的）收成胶囊，回执正文才用系统行卡片。
    const echo=/^\s*\/[a-z][\w-]*\s*$/i.test(String(turn.user.text||''));
    return '<div class="turn command-note-turn'+(echo?' command-note-echo':'')+'" id="msg'+turn.userIndex+'" data-turn-kind="command"><div class="command-note'+(echo?' command-note-label':'')+'" role="status" data-command-result="'+escapeHTML(turn.user.commandResult)+'">'+icon(commandIcon)+'<span>'+escapeHTML(turn.user.text)+'</span></div></div>';
  }
  if(kind==='note'){
    return '<div class="turn note-turn" id="msg'+turn.userIndex+'" data-turn-kind="note"><div class="system-note">'+escapeHTML(turn.user.text)+'</div></div>';
  }
  const text=String(turn.user.text??''),hasImages=Array.isArray(turn.user.images)&&turn.user.images.some(item=>typeof item==='string'&&item);
  const hasFiles=Array.isArray(turn.user.references)&&turn.user.references.some(item=>item&&typeof item.name==='string');
  if(!text&&!hasImages&&!hasFiles)return '';
  return '<div class="turn user-turn" id="msg'+turn.userIndex+'" data-turn-key="u'+turn.userIndex+'" data-turn-kind="user"><div class="turn-slot user-slot" data-slot="user">'+userSlotInnerHtml(turn)+'</div></div>';
}
function userFileReferencesMarkup(references){
  const list=(Array.isArray(references)?references:[]).filter(item=>item&&typeof item.name==='string'&&item.name);
  if(!list.length)return '';
  // 附件只展示名称：后端引用里的绝对路径不进入聊天 DOM。
  return '<div class="user-files" role="group" aria-label="'+escapeHTML(t('文件附件'))+'">'+list.map(item=>{
    const name=String(item.name);
    return '<span class="user-file-chip" title="'+escapeHTML(name)+'">'+icon('file')+'<span class="user-file-name">'+escapeHTML(name)+'</span></span>';
  }).join('')+'</div>';
}
function userImagesMarkup(images){
  const list=(Array.isArray(images)?images:[]).filter(item=>typeof item==='string'&&item);
  if(!list.length)return '';
  return '<div class="user-images" role="group" aria-label="'+escapeHTML(t('图片附件'))+'">'+list.map(path=>{
    const name=String(path).split(/[\\/]/).pop()||t('图片');
    return '<button type="button" class="user-image" data-do="user-image" data-value="'+escapeHTML(path)+'" data-image-name="'+escapeHTML(name)+'" aria-label="'+escapeHTML(t('预览图片 {name}',{name:name}))+'"><img src="/api/files?path='+encodeURIComponent(path)+'" alt="'+escapeHTML(name)+'" loading="lazy" decoding="async"></button>';
  }).join('')+'</div>';
}
function assistantTracePayload(turn){
  const tools=turn.assistants.flatMap(entry=>Array.isArray(entry.message.tools)?entry.message.tools:[]);
  const anyLive=turnIsLive(turn);
  const first=turn.assistants[0],last=turn.assistants.at(-1);
  const key=first.message.id||('msg'+first.index);
  return {tools,anyLive,first,last,key,message:{tools,runId:last.message.runId,runStatus:anyLive?'running':last.message.runStatus,runDurationMs:last.message.runDurationMs,reasoningTokens:turn.assistants.reduce((sum,entry)=>sum+messageReasoningTokens(entry.message),0),demo:false}};
}
function answerSlotHtml(entry){
  const message=entry.message,text=String(message.text??'');
  const note=finishReasonNote(message.finishReason);
  if(!text&&!message.streaming&&!note)return '';
  const id=String(message.id||('msg'+entry.index));
  const answer=text||message.streaming?answerMarkup(text,message.streaming,id):'';
  return '<div class="answer-slot" data-answer-id="'+escapeHTML(id)+'">'+answer+'<div class="answer-note-slot">'+note+'</div></div>';
}
// 一个回合的过程分段：连续的思考/工具步骤是一段「过程」，模型开始说话
// （assistant 正文）即结束该段；之后的新步骤另起一段。正文与过程按事件
// 顺序交替排列，而不是把所有工具堆在顶部、所有正文堆在底部。
// 每条 assistant 消息只带一份 text，但同一步里思考在正文前、工具调用在正文后；
// api-bridge 用 step.afterText 记录这一位置，旧数据回退为「思考在前、工具在后」。
function assistantFlowState(turn){
  const last=turn.assistants[turn.assistants.length-1];
  const turnLive=turnIsLive(turn);
  const blocks=[];
  let current=null;
  const pushSteps=(steps,entry)=>{
    if(!steps.length)return;
    const message=entry.message;
    if(!current){
      const first=steps[0]||{};
      const firstId=first.id?String(first.id):(String(message.id||('msg'+entry.index))+':'+blocks.length);
      const traceKey='seg:'+firstId;
      current={kind:'trace',key:'trace:'+traceKey,traceKey,steps:[],owners:[],reasoningTokens:0,firstEntry:entry};
      blocks.push(current);
    }
    for(const step of steps)current.steps.push(step);
    // 思考 token 只归属含思考步骤的这一段，避免第二段重复第一段的统计。
    if(steps.some(step=>step&&step.type==='thinking'))current.reasoningTokens+=messageReasoningTokens(message);
    if(!current.owners.includes(message))current.owners.push(message);
  };
  for(const entry of turn.assistants){
    const message=entry.message;
    // 与 ZCode 的空 reasoning 行过滤一致：run.status 先建的思考占位在步骤没有
    // 公开推理正文时不应成为永久过程行，否则 live 有、刷新回放又没有。
    const steps=(Array.isArray(message.tools)?message.tools:[])
      .filter(step=>!(step&&step.type==='thinking'&&!hasPublicReasoning(step)));
    const hasText=Boolean(String(message.text??''));
    const hasNote=Boolean(finishReasonNote(message.finishReason));
    if(!hasText&&hasNote){
      pushSteps(steps,entry);
      current=null;
      const id=String(message.id||('msg'+entry.index));
      blocks.push({kind:'answer',key:'answer:'+id,id,entry});
      continue;
    }
    if(!hasText){pushSteps(steps,entry);continue;}
    const pre=[],post=[];
    for(const step of steps){
      const after=step&&typeof step.afterText==='boolean'?step.afterText:Boolean(step&&step.type==='tool');
      (after?post:pre).push(step);
    }
    if(pre.length)pushSteps(pre,entry);
    current=null;
    const id=String(message.id||('msg'+entry.index));
    blocks.push({kind:'answer',key:'answer:'+id,id,entry});
    if(post.length)pushSteps(post,entry);
  }
  const hasTrace=blocks.some(block=>block.kind==='trace');
  if(!hasTrace){
    const statusHtml=renderRunStatus(last.message);
    if(statusHtml)blocks.unshift({kind:'status',key:'status',sig:statusHtml,html:statusHtml});
  }
  for(let i=0;i<blocks.length;i+=1){
    const block=blocks[i];
    if(block.kind!=='trace')continue;
    // 只有最后一个块是进行中的过程；被正文截断的旧过程视为已完成、自动收起。
    const live=turnLive&&i===blocks.length-1;
    const owners=block.owners;
    const lastOwner=owners[owners.length-1]||last.message;
    const reasoningTokens=Math.max(0,block.reasoningTokens||0);
    const runStatus=live?'running':(turnLive?'completed':(last.message.runStatus||''));
    block.live=live;
    block.payload={tools:block.steps,key:block.traceKey,runId:lastOwner.runId||last.message.runId,runStatus,runDurationMs:last.message.runDurationMs,reasoningTokens,demo:false};
    block.sig=traceBlockSignature(block);
  }
  const answerBlocks=blocks.filter(block=>block.kind==='answer');
  const finalAnswer=answerBlocks[answerBlocks.length-1]||null;
  for(const block of answerBlocks)block.isFinalAnswer=block===finalAnswer;
  return {blocks,turnLive,lastMessage:last.message,finalAnswerKey:finalAnswer?finalAnswer.key:''};
}
function traceBlockSignature(block){
  const payload=block.payload;
  return [
    'trace',payload.key,payload.live?1:0,resolveTraceOpen(payload.key,payload.runId,payload.live)?1:0,
    payload.runStatus||'',payload.runDurationMs??'',payload.reasoningTokens,
    payload.tools.map((step,index)=>traceStepFingerprint(step,payload.live)||('step-'+index)).join(',')
  ].join('|');
}
function traceBlockHtml(block){
  return '<div class="turn-slot trace-slot" data-slot="trace" data-flow-key="'+escapeHTML(block.key)+'" data-slot-sig="'+escapeHTML(block.sig)+'">'+renderRunTrace(block.payload,block.payload.key,block.live)+'</div>';
}
function statusBlockHtml(block){
  return '<div class="turn-slot trace-slot" data-slot="trace" data-flow-key="'+escapeHTML(block.key)+'" data-slot-sig="'+escapeHTML(block.sig)+'">'+block.html+'</div>';
}
function answerBlockHtml(entry,final){
  const html=answerSlotHtml(entry);
  if(!html)return '';
  const id=String(entry.message.id||('msg'+entry.index));
  return '<div class="turn-slot answers-slot'+(final?' is-final-answer':'')+'" data-slot="answers" data-flow-key="answer:'+escapeHTML(id)+'" data-answer-block="'+escapeHTML(id)+'">'+html+'</div>';
}
function assistantFlowHtml(state){
  return state.blocks.map(block=>{
    if(block.kind==='answer')return answerBlockHtml(block.entry,block.isFinalAnswer);
    if(block.kind==='trace')return traceBlockHtml(block);
    if(block.kind==='status')return statusBlockHtml(block);
    return '';
  }).join('');
}
function turnFoldStats(turn,state){
  const message=state.lastMessage||{};
  let thinkingMs=0;
  for(const entry of turn.assistants){
    const item=entry.message||{};
    const explicit=Number(item.thinkingMs);
    if(Number.isFinite(explicit)&&explicit>0){thinkingMs+=explicit;continue;}
    for(const step of (Array.isArray(item.tools)?item.tools:[])){
      if(step&&step.type==='thinking'&&Number.isFinite(Number(step.seconds)))thinkingMs+=Number(step.seconds)*1000;
    }
  }
  const steps=state.blocks.filter(block=>block.kind==='trace').flatMap(block=>block.steps||[]);
  const toolCounts={write:0,shell:0,read:0,search:0,tool:0};
  for(const step of steps){
    if(!step||step.type!=='tool')continue;
    const raw=String(step.label||step.name||'');
    const kind=String(step.kind||'');
    if(kind==='modify'||kind==='write'||kind==='edit'||isFileChange(step))toolCounts.write++;
    else if(kind==='shell')toolCounts.shell++;
    else if(/搜索|检索|查找|search|grep|glob/i.test(raw))toolCounts.search++;
    else if(kind==='read')toolCounts.read++;
    else toolCounts.tool++;
  }
  const {count,added,removed}=traceStats(steps);
  const elapsed=Number.isFinite(Number(message.runDurationMs))?Number(message.runDurationMs):null;
  return {thinkingMs,toolCounts,count,added,removed,elapsed,status:String(message.runStatus||'')};
}
function turnFoldStatsHtml(turn,state){
  const stats=turnFoldStats(turn,state);
  const parts=[];
  const status={completed:t('已完成'),cancelled:t('已停止'),failed:t('运行失败'),interrupted:t('已中断')}[stats.status]||'';
  if(status)parts.push('<strong class="turn-fold-status">'+escapeHTML(status)+'</strong>');
  if(stats.elapsed!==null)parts.push(escapeHTML(formatRunDuration(stats.elapsed)));
  parts.push(escapeHTML(t('思考')+' '+formatRunDuration(stats.thinkingMs)));
  if(stats.toolCounts.write)parts.push(escapeHTML(t('编辑 {n} 次',{n:stats.toolCounts.write})));
  if(stats.toolCounts.shell)parts.push(escapeHTML(t('Shell {n} 次',{n:stats.toolCounts.shell})));
  if(stats.toolCounts.read)parts.push(escapeHTML(t('读取 {n} 次',{n:stats.toolCounts.read})));
  if(stats.toolCounts.search)parts.push(escapeHTML(t('搜索 {n} 次',{n:stats.toolCounts.search})));
  if(stats.toolCounts.tool)parts.push(escapeHTML(t('工具 {n} 次',{n:stats.toolCounts.tool})));
  if(stats.count)parts.push(escapeHTML(t('修改 {n} 个文件',{n:stats.count})));
  return parts.join('<span class="turn-fold-sep" aria-hidden="true"> · </span>');
}
function turnFoldButtonHtml(turn,state){
  const open=resolveTurnProcessOpen(turn,state.turnLive);
  return '<button type="button" class="turn-fold-summary" data-do="toggle-turn-process" data-value="'+escapeHTML(turnFoldKey(turn))+'" data-run-id="'+escapeHTML(turnFoldRunId(turn))+'" aria-expanded="'+(open?'true':'false')+'" aria-label="'+escapeHTML(t(open?'收起本轮过程':'展开本轮过程'))+'">'
    +'<span class="turn-fold-state" aria-hidden="true">'+icon('spark')+'</span>'
    +'<span class="turn-fold-text">'+turnFoldStatsHtml(turn,state)+'</span>'
    +'<span class="turn-fold-action">'+escapeHTML(t(open?'收起':'展开'))+'</span>'
    +'<span class="turn-fold-chevron" aria-hidden="true">'+icon('chevron')+'</span>'
    +'</button>';
}
function turnFoldSlotHtml(turn,state){
  return '<div class="turn-slot turn-fold-slot" data-slot="fold">'+turnFoldButtonHtml(turn,state)+'</div>';
}
function actionsSlotHtml(turnIndex,label){
  return copyActionButton('copy-answer',turnIndex,label)+copyFeedbackMarkup();
}
function turnAssistantMarkup(turn){
  if(!turn.assistants.length)return '';
  const state=assistantFlowState(turn);
  const foldOpen=resolveTurnProcessOpen(turn,state.turnLive);
  const foldState=state.turnLive?'live':(foldOpen?'expanded':'collapsed');
  const foldHtml=state.turnLive?'':turnFoldSlotHtml(turn,state);
  const first=turn.assistants[0];
  // P16-1 父回合子代理卡片：合并本回合各消息 msg.agents；无真实 agents 不渲染空块。
  const turnAgents=mergeTurnAgents(turn.assistants);
  // 交付文件：本回合任一步骤登记过 deliverables 就渲染可打开/可定位卡片。
  const turnDeliverables=turn.assistants.flatMap(entry=>(Array.isArray(entry.message.tools)?entry.message.tools:[])
    .flatMap(step=>Array.isArray(step.deliverables)?step.deliverables:[]));
  return '<div class="turn assistant-turn" id="msg'+first.index+'" data-turn-key="a'+first.index+'" data-turn-kind="assistant" data-turn-process="'+foldState+'">'+
    foldHtml+
    assistantFlowHtml(state)+
    '<div class="turn-slot actions-slot" data-slot="actions">'+actionsSlotHtml(turn.userIndex,t('复制回答'))+'</div>'+
    '<div class="turn-slot deliverables-slot" data-slot="deliverables">'+(turnDeliverables.length?deliverableCards(turnDeliverables,current().id):'')+'</div>'+
    '<div class="turn-slot agents-slot" data-slot="agents">'+(turnAgents.length?turnAgentCards(turnAgents):'')+'</div>'+
    '</div>';
}
function userSlotSignature(turn){
  const user=turn.user||{};
  return [turnUserKind(user),user.compaction||'',String(user.text||'').length,mdStrHash(user.text||''),(Array.isArray(user.images)?user.images:[]).join(','),(Array.isArray(user.references)?user.references.map(item=>String(item&&item.name||'')):[]).join(','),user.commandResult||'',user.synthetic?1:0,user.injection?1:0,user.ts||''].join('|');
}
function userSignature(turn){
  return turn.user?userSlotSignature(turn):'-';
}
function traceStepFingerprint(step,live){
  if(!step)return '';
  return [
    step.id||'',step.type||'',step.status||'',step.active?1:0,step.kind||'',step.label||step.name||'',
    step.durationMs??'',step.exitCode??'',step.background?String(step.background.status||'')+':'+String(step.background.shellId||''):'',
    typeof step.output==='string'?step.output.length:'',typeof step.shellOutput==='string'?step.shellOutput.length:'',
    step.diff?[step.diff.path||step.file||'',step.diff.plus??'',step.diff.minus??''].join('~'):'',
    hasPublicReasoning(step)?1:0,step.type==='thinking'?(resolveCotOpen(step,live)?1:0):''
  ].join('|');
}
function traceSlotSignature(turn){
  const state=assistantFlowState(turn);
  const traces=state.blocks.filter(block=>block.kind==='trace');
  if(!traces.length){
    const payload=assistantTracePayload(turn);
    return ['status',payload.key,payload.anyLive?1:0,payload.last.message.runStatus||'',payload.last.message.runDurationMs??'',payload.last.message===activeRunMessage?1:0,isLiveTrace(payload.last.message)?1:0].join('|');
  }
  return traces.map(block=>{
    const payload=block.payload,tools=payload.tools,live=payload.live;
    return [
      'trace',payload.key,live?1:0,resolveTraceOpen(payload.key,payload.runId,live)?1:0,
      payload.runStatus||'',payload.runDurationMs??'',payload.reasoningTokens,
      tools.map((step,index)=>traceStepFingerprint(step,live)||('step-'+index)).join(',')
    ].join('|');
  }).join('~~');
}
function answersSlotSignature(turn){
  return turn.assistants.map(entry=>{
    const message=entry.message;
    const text=String(message.text??'');
    return [message.id||('msg'+entry.index),text.length,text.slice(0,16),text.slice(-16),message.streaming?1:0,message.finishReason||''].join('|');
  }).join('~');
}
function actionsSlotSignature(turn){
  return 'actions:'+turn.assistants.map(entry=>entry.index).join(',');
}
function deliverablesSlotSignature(turn){
  const items=turn.assistants.flatMap(entry=>(Array.isArray(entry.message.tools)?entry.message.tools:[])
    .flatMap(step=>Array.isArray(step.deliverables)?step.deliverables:[]));
  return items.map(item=>[item&&item.id,item&&item.name,item&&item.size,item&&item.description].join('~')).join('|');
}
function agentsSlotSignature(turn){
  return mergeTurnAgents(turn.assistants).map(agent=>[
    agent&&(agent.id||agent.agent_id),agent&&agent.name,agent&&agent.status,agent&&agent.description,agent&&agent.kind
  ].join('~')).join('|');
}
function assistantSignature(turn){
  // 只描述节点身份；工具/思考/答案变化由各自槽位签名处理，避免整段重建。
  return turn.assistants.map(entry=>entry.message.id||('msg'+entry.index)).join('|');
}
function renderMessageTurns(){return turnList().map(turn=>turnUserMarkup(turn)+turnAssistantMarkup(turn)).join('');}
function directSlot(node,name){
  for(const child of node.children){if(child.dataset&&child.dataset.slot===name)return child;}
  return null;
}
function syncUserSegment(node,turn){
  const kind=turnUserKind(turn.user);
  if(node.dataset.turnKind!==kind)return false;
  // 命令回执/系统注释直接整段替换；“用户气泡”才保留节点做槽位级同步。
  if(kind!=='user')return false;
  const slot=directSlot(node,'user');
  if(!slot)return false;
  const sig=userSlotSignature(turn);
  if(slot.dataset.slotSig!==sig){
    slot.innerHTML=userSlotInnerHtml(turn);
    slot.dataset.slotSig=sig;
  }
  return true;
}
function syncTraceSlot(node,turn){
  const state=assistantFlowState(turn);
  const blocks=state.blocks.filter(block=>block.kind==='trace'||block.kind==='status');
  const existing=new Map([...node.children].filter(child=>child.dataset&&child.dataset.flowKey&&child.dataset.slot==='trace').map(child=>[child.dataset.flowKey,child]));
  for(const block of blocks){
    let wrapper=existing.get(block.key);
    const previousIds=wrapper
      ?new Set([...wrapper.querySelectorAll('[data-enter-id]')].map(node=>node.getAttribute('data-enter-id')))
      :new Set();
    if(wrapper){existing.delete(block.key);}
    else{
      wrapper=nodeFromHtml(block.kind==='status'?statusBlockHtml(block):'<div class="turn-slot trace-slot" data-slot="trace" data-flow-key="'+escapeHTML(block.key)+'"></div>');
      if(!wrapper)return false;
      node.appendChild(wrapper);
    }
    if(wrapper.dataset.slotSig!==block.sig){
      wrapper.innerHTML=block.kind==='status'?block.html:renderRunTrace(block.payload,block.payload.key,block.live);
      if(block.kind==='trace')markTraceEntering(wrapper,previousIds);
      wrapper.dataset.slotSig=block.sig;
    }
  }
  for(const stale of existing.values())stale.remove();
  return true;
}
function syncAnswersSlot(node,turn){
  const existing=[...node.children].filter(child=>child.dataset&&child.dataset.slot==='answers');
  const byId=new Map(existing.map(child=>[child.dataset.answerBlock,child]));
  for(const entry of turn.assistants){
    const message=entry.message,text=String(message.text??'');
    if(!text&&!message.streaming&&!finishReasonNote(message.finishReason))continue;
    const id=String(message.id||('msg'+entry.index));
    let block=byId.get(id)||null;
    let answerSlot=block?block.querySelector('.answer-slot'):null;
    if(block)byId.delete(id);
    if(!answerSlot){
      answerSlot=nodeFromHtml(answerSlotHtml(entry));
      if(!answerSlot)continue;
      if(block)block.appendChild(answerSlot);
      else{
        block=nodeFromHtml(answerBlockHtml(entry));
        if(!block)continue;
        node.appendChild(block);
      }
      markAnswerEntering(block.querySelector('.answer'));
    }else{
      const answer=answerSlot.querySelector('.answer');
      if(answer){
        updateAnswerElement(answer,text);
        if(message.streaming)answer.setAttribute('data-stream-answer','true');
        else answer.removeAttribute('data-stream-answer');
      }
      const note=answerSlot.querySelector('.answer-note-slot');
      if(note){
        const noteHtml=finishReasonNote(message.finishReason);
        if(note.innerHTML!==noteHtml)note.innerHTML=noteHtml;
      }
    }
  }
  for(const stale of byId.values())stale.remove();
  return true;
}
function syncAssistantFlowOrder(node,turn){
  const state=assistantFlowState(turn);
  const children=[...node.children];
  const flow=new Map();
  for(const child of children)if(child.dataset&&child.dataset.flowKey)flow.set(child.dataset.flowKey,child);
  const keep=new Set();
  for(const block of state.blocks){
    const child=flow.get(block.key);
    if(child)keep.add(child);
  }
  for(const child of flow.values())if(!keep.has(child))child.remove();
  const anchor=children.find(child=>child.dataset&&child.dataset.slot==='actions')||null;
  let ref=anchor;
  for(let i=state.blocks.length-1;i>=0;i-=1){
    const child=flow.get(state.blocks[i].key);
    if(!child||!keep.has(child))continue;
    if(child.parentNode!==node||child.nextSibling!==ref)node.insertBefore(child,ref);
    ref=child;
  }
  return true;
}
function syncActionsSlot(node,turn){
  const slot=directSlot(node,'actions');
  if(!slot)return false;
  const sig=actionsSlotSignature(turn);
  if(slot.dataset.slotSig!==sig){
    slot.innerHTML=actionsSlotHtml(turn.userIndex,t('复制回答'));
    slot.dataset.slotSig=sig;
  }
  return true;
}
function syncDeliverablesSlot(node,turn){
  const slot=directSlot(node,'deliverables');
  if(!slot)return false;
  const sig=deliverablesSlotSignature(turn);
  if(slot.dataset.slotSig!==sig){
    const items=turn.assistants.flatMap(entry=>(Array.isArray(entry.message.tools)?entry.message.tools:[])
      .flatMap(step=>Array.isArray(step.deliverables)?step.deliverables:[]));
    slot.innerHTML=items.length?deliverableCards(items,current().id):'';
    slot.dataset.slotSig=sig;
  }
  return true;
}
function syncAgentsSlot(node,turn){
  const slot=directSlot(node,'agents');
  if(!slot)return false;
  const sig=agentsSlotSignature(turn);
  if(slot.dataset.slotSig!==sig){
    const agents=mergeTurnAgents(turn.assistants);
    slot.innerHTML=agents.length?turnAgentCards(agents):'';
    slot.dataset.slotSig=sig;
  }
  return true;
}
function syncAssistantSegment(node,turn){
  if(!turn.assistants.length)return false;
  if(!syncTraceSlot(node,turn))return false;
  if(!syncAnswersSlot(node,turn))return false;
  syncAssistantFlowOrder(node,turn);
  return syncActionsSlot(node,turn)&&syncDeliverablesSlot(node,turn)&&syncAgentsSlot(node,turn)&&syncTurnFoldSlot(node,turn);
}
function syncTurnFoldSlot(node,turn){
  const state=assistantFlowState(turn);
  const live=state.turnLive;
  const open=resolveTurnProcessOpen(turn,live);
  node.dataset.turnProcess=live?'live':(open?'expanded':'collapsed');
  for(const child of [...node.children]){
    if(child.dataset&&child.dataset.slot==='answers'){
      child.classList.toggle('is-final-answer',Boolean(state.finalAnswerKey)&&child.dataset.flowKey===state.finalAnswerKey);
    }
  }
  let slot=directSlot(node,'fold');
  if(live){
    if(slot)slot.remove();
    return true;
  }
  if(!slot){
    slot=nodeFromHtml('<div class="turn-slot turn-fold-slot" data-slot="fold"></div>');
    if(!slot)return false;
    node.insertBefore(slot,node.firstChild);
  }
  const html=turnFoldButtonHtml(turn,state);
  const sig=[turnFoldKey(turn),turnFoldRunId(turn),open?1:0,html].join('|');
  if(slot.dataset.foldSig!==sig){
    slot.innerHTML=html;
    slot.dataset.foldSig=sig;
  }
  return true;
}
function segmentFreshHtml(segment){
  if(segment.kind==='assistant')return turnAssistantMarkup(segment.turn);
  if(segment.kind==='user')return turnUserMarkup(segment.turn);
  return segment.html;
}
function syncSegmentNode(node,segment){
  if(segment.kind==='assistant')return syncAssistantSegment(node,segment.turn);
  if(segment.kind==='user')return syncUserSegment(node,segment.turn);
  return true;
}
// 窗口化：DOM 只挂最近 FEED_WINDOW_SEGMENTS 段，更早的 HTML 留在缓存里，
// 滚到顶部再补载。3,000 轮会话的布局开销因此与轮数无关。
const FEED_WINDOW_SEGMENTS=120;
function segmentSyncSignature(segment){
  if(segment.kind==='assistant'){
    return [traceSlotSignature(segment.turn),answersSlotSignature(segment.turn),actionsSlotSignature(segment.turn),deliverablesSlotSignature(segment.turn),agentsSlotSignature(segment.turn)].join('||');
  }
  if(segment.kind==='user'&&turnUserKind(segment.turn.user)==='user')return userSlotSignature(segment.turn);
  return segment.sig;
}
function feedSegments(){
  const previous=feedCache&&feedCache.view===renderedConversation&&Array.isArray(feedCache.segments)?feedCache.segments:null;
  const byKey=previous?new Map(previous.map(segment=>[segment.key,segment])):null;
  const segments=[];
  const reuse=(key,sig,build)=>{
    const hit=byKey&&byKey.get(key);
    return hit&&hit.sig===sig?hit.html:build();
  };
  for(const turn of turnList()){
    const userSig=userSignature(turn);
    const userHtml=reuse('u'+turn.userIndex,userSig,()=>turnUserMarkup(turn));
    if(userHtml){
      const segment={key:'u'+turn.userIndex,kind:'user',sig:userSig,html:userHtml,turn};
      segment.syncSig=segmentSyncSignature(segment);
      segments.push(segment);
    }
    if(turn.assistants.length){
      const assistantSig=assistantSignature(turn);
      const assistantHtml=reuse('a'+turn.assistants[0].index,assistantSig,()=>turnAssistantMarkup(turn));
      if(assistantHtml){
        const segment={key:'a'+turn.assistants[0].index,kind:'assistant',sig:assistantSig,html:assistantHtml,turn};
        segment.syncSig=segmentSyncSignature(segment);
        segments.push(segment);
      }
    }
  }
  return segments;
}
function loadEarlierFeed(){
  const cache=feedCache;
  if(!cache||cache.view!==renderedConversation||!Array.isArray(cache.segments)||cache.start<=0)return;
  const conversation=$('conversation'),feed=$('feed');
  const from=Math.max(0,cache.start-FEED_WINDOW_SEGMENTS);
  const fragment=document.createDocumentFragment();
  enterMotionSuppressed=true;
  try{
    for(let i=from;i<cache.start;i++){
      const segment=cache.segments[i];
      const el=nodeFromHtml(segment.html);
      if(!el)return;
      syncSegmentNode(el,segment);
      fragment.appendChild(el);
    }
  }finally{
    enterMotionSuppressed=false;
  }
  const beforeHeight=feed.scrollHeight,beforeTop=feed.scrollTop;
  conversation.insertBefore(fragment,conversation.firstChild);
  cache.start=from;cache.expanded=true;cache.nodes=[...conversation.children];
  feed.scrollTop=beforeTop+(feed.scrollHeight-beforeHeight);
}
// 增量补丁：keyed 复用 turn 节点，只同步槽位；助手答案根节点不因 trace 变化重建。
let feedCache=null;
function nodeFromHtml(html){
  const template=document.createElement('template');
  template.innerHTML=html;
  return template.content.firstElementChild;
}
function patchConversation(conversation,segments){
  const cache=feedCache;
  if(!cache||cache.view!==renderedConversation)return false;
  const desiredStart=cache.expanded===true?Math.min(cache.start,segments.length):Math.max(0,segments.length-FEED_WINDOW_SEGMENTS);
  const desired=segments.slice(desiredStart);
  const oldByKey=new Map();
  for(let i=0;i<cache.nodes.length;i+=1){
    const entry=cache.entries[cache.start+i];
    if(entry&&cache.nodes[i])oldByKey.set(entry.key,{node:cache.nodes[i],entry});
  }
  const nextNodes=[];
  for(const segment of desired){
    const old=oldByKey.get(segment.key);
    let node=old&&old.node;
    let synced=false;
    if(node&&node.parentNode===conversation){
      const unchanged=old.entry.key===segment.key&&old.entry.sig===segment.sig&&old.entry.syncSig===segment.syncSig;
      const userKind=segment.kind==='user'?turnUserKind(segment.turn.user):'';
      const userKindChanged=segment.kind==='user'&&node.dataset.turnKind!==userKind;
      if(!unchanged){
        synced=!userKindChanged&&syncSegmentNode(node,segment);
      }else synced=true;
    }
    if(!synced){
      const fresh=nodeFromHtml(segmentFreshHtml(segment)||segment.html);
      if(!fresh)return false;
      if(segment.kind==='assistant')markAssistantEntering(fresh);
      if(node&&node.parentNode===conversation)node.replaceWith(fresh);
      node=fresh;
    }
    nextNodes.push(node);
  }
  const keep=new Set(nextNodes);
  for(const child of[...conversation.children])if(!keep.has(child))child.remove();
  for(let i=0;i<nextNodes.length;i+=1){
    const node=nextNodes[i],current=conversation.children[i];
    if(node.parentNode!==conversation||current!==node)conversation.insertBefore(node,current||null);
  }
  cache.start=desiredStart;
  cache.nodes=nextNodes;
  cache.entries=segments.map(segment=>({key:segment.key,sig:segment.sig,syncSig:segment.syncSig}));
  cache.segments=segments;
  return true;
}
function resetSessionFileTabs(session){
  const demoDefault=Boolean(session&&session.demo&&files&&files['App.py']);
  openFiles=demoDefault?['App.py']:[];
  selectedFile=demoDefault?'App.py':null;
  selectedTraceDiff=null;
  textPreview=null;
}
function renderFeed() {
  const conversation=$('conversation'),feed=$('feed');
  const viewId=isHome?null:active;
  const sameView=viewId===renderedConversation;
  // 回填期间不做整表重建、不读 scrollHeight：这两件事在 3,000 轮会话上是
  // O(节点数) 的布局开销，正是 900ms+ 长任务的主要来源。
  const replaying=!!(window.__budianApiBridgeDebug?.state?.replaying);
  const follow=!sameView||(!replaying&&isNearScrollEnd(feed,48));
  const scrollTop=feed.scrollTop;
  if(!sameView){resetSessionMemory();resetConversationOverrides();resetSessionFileTabs(current());selectedTraceDiff=null;textPreview=null;reconcilePendingModelSelection(current());agentOverview={agents:[],background:[],at:0};}
  renderedTraceState=sameView&&!replaying?readTraceView(conversation):new Map();
  const focusKey=sameView?traceFocusKey(document.activeElement):'';
  renderedConversation=viewId;
  $('app').classList.toggle('home-mode',isHome); $('app').classList.toggle('chat-mode',!isHome); $('home').hidden=!isHome; $('feed').hidden=isHome;
  if(isHome&&typeof window.fitHomeGreeting==='function')window.fitHomeGreeting();
  $('crumbTitle').textContent=isHome?t('新建对话'):current().name;
  // chat 模式解除 hidden，让顶栏显示当前会话标题；home 模式保持隐藏。
  $('crumbTitle').hidden=isHome;
  $('prompt').placeholder=t('输入提示… / 命令 · @ 引用');
  document.querySelector('.reveal-left').innerHTML=icon(isHome?'menu':'panel');

  // 只按「演示会话」区分；首页/自动恢复时 isHome 可能仍为 true，但会话消息已经在 current() 里。
  const segments=current().demo?null:feedSegments();
  if(segments){
    if(sameView&&patchConversation(conversation,segments)){if(!replaying)restoreTraceView(conversation);}
    else{
      const windowStart=Math.max(0,segments.length-FEED_WINDOW_SEGMENTS);
      const html=segments.slice(windowStart).map(segment=>segmentFreshHtml(segment)||segment.html).join('');
      if(!html.trim())conversation.innerHTML='<div class="conversation-empty"><span class="budian" aria-hidden="true"></span><p>'+t('还没有消息')+'</p><small>'+t('从下方输入提示，开始这段对话。')+'</small></div>';
      else conversation.innerHTML=html;
      feedCache={view:viewId,entries:segments.map(segment=>({key:segment.key,sig:segment.sig,syncSig:segment.syncSig})),segments,start:windowStart,nodes:[...conversation.children]};
      restoreTraceView(conversation);
    }
  }else{
    let html='';
    if(current().demo) html=
      '<div class="turn user-turn" id="turn0" data-turn-kind="user"><div class="turn-slot user-slot" data-slot="user"><span class="turn-meta sr-only">'+t('你')+' '+t('今天')+' 09:41</span><div class="user-media"></div><div class="user-message">按手写 PRD 整理工作区首页。保持界面简洁，任务、文件和子代理都可以随时查看。</div></div></div>'+
      '<div class="turn assistant-turn" id="turn1" data-turn-kind="assistant"><div class="turn-slot trace-slot" data-slot="trace">'+toolTrace('demo')+'</div>'+
      '<div class="turn-slot answers-slot" data-slot="answers"><div class="answer-slot"><div class="answer"><p class="answer-p">好的。我先读取工作区约定，再整理三栏布局和输入框交互。</p>'+
      '<p class="answer-p">首页结构已搭好，当前的改动在 <button class="inline-file" data-do="file" data-value="App.py">App.py</button> 和 <span class="file-reference"><button class="inline-file" data-do="file" data-value="ui.css">ui.css</button>。</span>\n我会按任务需要安排子代理，接着完成任务面板和文件差异预览。</p></div></div></div>'+
      '<div class="turn-slot agents-slot" data-slot="agents"><div class="agent-links">'+agentLaunches(current().agents||[])+'</div></div></div>';
    html+=renderMessageTurns();
    if(!html.trim())html='<div class="conversation-empty"><span class="budian" aria-hidden="true"></span><p>'+t('还没有消息')+'</p><small>'+t('从下方输入提示，开始这段对话。')+'</small></div>';
    conversation.innerHTML=html;
    feedCache=null;
    restoreTraceView(conversation);
  }
  syncAgentClock();
  if(focusKey)[...conversation.querySelectorAll('.run-trace summary,.run-trace button,[data-trace-scroll]')].find(node=>traceFocusKey(node)===focusKey)?.focus({preventScroll:true});
  if(!replaying){$('timeline').hidden=isHome;renderTimeline();}
  $('feed').onmouseup=()=>{
    const selection=window.getSelection();
    const answer=selection?.anchorNode?.parentElement?.closest('.answer');
    if(answer&&answer.contains(selection.focusNode)&&selection.toString().trim()) {
      $('references').hidden=false;
      $('references').innerHTML=button('quote',icon('copy')+t('引用'),selection.toString(),'chip');
    }
  };
  $('feed').onscroll=()=>{
    updateScrollBottomButton();
    if($('feed').scrollTop<=80&&!window.__budianApiBridgeDebug?.state?.replaying)loadEarlierFeed();
  };
  if(!replaying)updateSendControl();
  if(!replaying){renderSessions();renderStrip();renderInspector();}
  if(!isHome&&!replaying)feed.scrollTop=follow?feed.scrollHeight:scrollTop;
  updateScrollBottomButton();
}
// 快速索引预览取第一句：按句末标点截断，无标点时取整段（换行折叠为空格）。
function firstSentence(text){
  const raw=String(text||'').replace(/\s+/g,' ').trim();
  if(!raw)return '';
  const match=raw.match(/^[^。！？!?…]*[。！？!?…]/);
  return (match?match[0]:raw).trim();
}
function renderTimeline(){
  const turns=[...$('conversation').querySelectorAll('.turn')];
  const pairs=[];
  for(const turn of turns){
    if(turn.classList.contains('pending-turn'))continue;
    if(turn.classList.contains('user-turn'))pairs.push({id:turn.id,user:firstSentence(turn.querySelector('.user-message')?.textContent),assistant:''});
    else if(pairs.length&&!pairs.at(-1).assistant)pairs.at(-1).assistant=firstSentence(turn.querySelector('.answer')?.textContent);
  }
  // 只有一轮对话时，时间线是一条孤立的短横线；留空并隐藏，等第二轮再出现。
  const emptyTimeline=isHome||pairs.length<=1;
  $('timeline').hidden=emptyTimeline;
  $('timeline').innerHTML=emptyTimeline?'':pairs.map((pair,index)=>'<button type="button" class="jump-mark" data-do="jump" data-value="'+escapeHTML(pair.id)+'" style="--timeline-index:'+index+'" aria-label="'+t('定位第 {n} 轮对话',{n:index+1})+'" aria-expanded="false"><span class="jump-preview"><span><b>'+t('你')+'</b>'+escapeHTML(pair.user)+'</span><span><b>'+t('模型')+'</b>'+escapeHTML(pair.assistant||t('等待回复'))+'</span></span></button>').join('');
}
function formatRunDuration(milliseconds){
  const seconds=Math.max(0,Math.floor(milliseconds/1000));
  const hours=Math.floor(seconds/3600),minutes=Math.floor(seconds%3600/60),remaining=seconds%60;
  if(typeof budianLang==='function'&&budianLang()==='en') {
    if(hours)return hours+'h '+minutes+'m '+remaining+'s';
    if(minutes)return minutes+'m '+remaining+'s';
    return remaining+'s';
  }
  if(hours)return hours+' 小时 '+minutes+' 分 '+remaining+' 秒';
  if(minutes)return minutes+' 分 '+remaining+' 秒';
  return remaining+' 秒';
}
// PRD §9：写入/修改的代码差异实时刷新（每秒）。后端在工具完成时发 file.changed；
// 这里每秒重算并刷新统计/差异面板，保证运行期间 UI 与最新数据同步（无数据时无副作用）。
let liveDiffTimer=null;
function refreshLiveDiffStats(){
  if(!busy)return;
  const tools=Array.isArray(activeRunMessage?.tools)?activeRunMessage.tools:[];
  const editing=tools.some(step=>step.type==='tool'&&(step.kind==='modify'||step.kind==='write'||step.kind==='edit'));
  if(!editing)return;
  try{renderStrip();}catch{}
  try{if(tab==='files')renderInspector();}catch{}
}
function startRunClock(){
  clearInterval(runClock);runStartedAt=Date.now();
  runClock=setInterval(()=>{const target=$('runElapsed');if(busy&&target)target.textContent=formatRunDuration(Date.now()-runStartedAt);if(statusPreviewOpen)renderStatusPreview(statusPreviewTarget);refreshLiveDiffStats();},1000);
}
function stopRunClock(){clearInterval(runClock);runClock=null;runStartedAt=null;clearInterval(liveDiffTimer);liveDiffTimer=null;}
function clearRunTimers(){clearTimeout(timer);clearTimeout(thinkingTimer);clearTimeout(toolTimer);clearTimeout(streamTimer);}
function finishMockRun(message,text,token){
  if(token!==runToken||!busy)return;
  const characters=Array.from('修改已完成，代码差异已整理；本轮改动共 3 个文件。');
  message.streaming=true;renderFeed();
  let cursor=0;
  const stream=()=>{
    if(token!==runToken||!busy)return;
    message.text+=characters.slice(cursor,cursor+2).join('');cursor+=2;
    window.zdUpdateAnswerContent(message);
    if(cursor<characters.length){streamTimer=setTimeout(stream,44);return;}
    message.streaming=false;message.runStatus='completed';message.runDurationMs=Date.now()-runStartedAt;
    busy=false;activeRunMessage=null;stopRunClock();renderFeed();
    if(/提问|选择|选项/.test(text)){questionIndex=0;questionAnswers=[];question();}
    if(queue.length){const next=queue.shift();renderQueue();noteSlashModelSelection(next);send(next);}
  };
  streamTimer=setTimeout(stream,100);
}
function runMockToolSequence(session,text){
  const token=++runToken;
  activeRunMessage={role:'assistant',text:'',tools:[],streaming:true,demo:true,id:'mock-'+token};
  session.messages.push(activeRunMessage);
  const message=activeRunMessage;
  const operations=demoTools;
  const runOperation=index=>{
    if(token!==runToken||!busy)return;
    if(index>=operations.length){finishMockRun(message,text,token);return;}
    const thought={type:'thinking',id:'thought-'+token+'-'+index,seconds:1,active:true,afterText:Boolean(message.text)};
    message.tools.push(thought);renderFeed();
    let seconds=1;
    const think=()=>{
      if(token!==runToken||!busy)return;
      if(seconds>=5){
        thought.active=false;
        const operation=operations[index];
        const tool={type:'tool',id:'tool-'+token+'-'+index,kind:operation.kind,label:operation.label,command:operation.command,status:'running',afterText:Boolean(message.text)};
        message.tools.push(tool);renderFeed();
        toolTimer=setTimeout(()=>{
          if(token!==runToken||!busy)return;
          Object.assign(tool,operation,{status:'done'});renderFeed();
          runOperation(index+1);
        },700);
        return;
      }
      seconds++;thought.seconds=seconds;
      document.querySelectorAll('.thinking-seconds[data-step="'+thought.id+'"]').forEach(counter=>{counter.textContent=String(seconds);});
      thinkingTimer=setTimeout(think,1000);
    };
    thinkingTimer=setTimeout(think,1000);
  };
  renderFeed();
  const intro=Array.from('我先按目标检查工作区，再逐项完成修改。');
  let introIndex=0;
  const streamIntro=()=>{
    if(token!==runToken||!busy)return;
    message.text+=intro.slice(introIndex,introIndex+2).join('');introIndex+=2;
    window.zdUpdateAnswerContent(message);
    if(introIndex<intro.length){streamTimer=setTimeout(streamIntro,48);return;}
    message.streaming=false;renderFeed();
  };
  streamTimer=setTimeout(streamIntro,80);
  runOperation(0);
}
function stopMockRun(){
  ++runToken;clearRunTimers();
  if(activeRunMessage){
    activeRunMessage.streaming=false;
    activeRunMessage.runStatus='cancelled';
    activeRunMessage.runDurationMs=Date.now()-runStartedAt;
    const last=activeRunMessage.tools?.at(-1);
    if(last?.type==='thinking')last.active=false;
    if(last?.type==='tool'&&last.status==='running')last.status='stopped';
  }
  activeRunMessage=null;pendingRun=null;busy=false;stopRunClock();
}
function updateSendControl(){
  const hasContent=Boolean($('prompt').value.trim()||refs.some(r=>typeof r==='object'&&r.attachment));
  const queued=busy&&hasContent;
  const stopping=busy&&!queued;
  // 空输入时发送键应当不可点：此前可以点击但没有任何反应（审计 P2）。
  $('send').disabled=!busy&&!hasContent;
  $('send').classList.toggle('is-stop',stopping);
  $('send').innerHTML=icon(stopping?'stop':'send');
  $('send').setAttribute('aria-label',t(busy?(queued?'追加消息':'停止运行'):'发送消息'));
  $('send').title=t(busy?(queued?'追加消息':'停止运行'):'发送消息');
}
// 兼容 bridge 存的 epoch ms 与后端 ISO 字符串两种 started_at
function goalStartMs(goal){
  const raw=goal&&goal.started_at;
  if(typeof raw==='number'&&Number.isFinite(raw)&&raw>0)return raw;
  if(typeof raw==='string'){const parsed=Date.parse(raw);if(Number.isFinite(parsed))return parsed;}
  return NaN;
}
let goalTick=null;
function ensureGoalTicker(){
  const need=!isHome&&bridgeGoalSid()&&(()=>{const goal=currentGoalRecord();return goal&&String(goal.status||'active')==='active'&&Number.isFinite(goalStartMs(goal));})();
  if(need&&!goalTick)goalTick=setInterval(()=>{
    const chip=document.querySelector('.context-chip.goal-chip small');
    const ms=goalStartMs(currentGoalRecord());
    if(chip&&Number.isFinite(ms))chip.textContent=formatRunDuration(Date.now()-ms);
  },1000);
  else if((!need)&&goalTick){clearInterval(goalTick);goalTick=null;}
}
// 保留品牌和型号，不能把不同模型都简写成 Flash。
const MODEL_SHORT_NAMES={
  'deepseek-v4.1-flash':'DeepSeek V4.1 Flash','deepseek-flash':'DeepSeek Flash',
  'DeepSeek-Flash':'DeepSeek V4.1 Flash',
  'glm-5.3':'GLM-5.3','glm-5.4':'GLM-5.4','minimax-m4':'MiniMax M4','MiniMax-M4':'MiniMax M4',
  'kimi-k3.1-pro':'Kimi K3.1 Pro',
  'claude-haiku-5-5':'Claude Haiku 5.5','gpt-6-luna':'GPT-6 Luna',
};
function shortModelName(id){
  const key=String(id||'');
  if(MODEL_SHORT_NAMES[key])return MODEL_SHORT_NAMES[key];
  const tail=key.split('/').pop();
  if(MODEL_SHORT_NAMES[tail])return MODEL_SHORT_NAMES[tail];
  return tail;
}

function renderStrip() {
  const permissionLabel=t(permission==='full'?'完全权限':'自动审批');
  $('permission').innerHTML=icon(permission==='full'?'shieldAlert':'shield')+'<span class="tool-label">'+permissionLabel+'</span>'+icon('down');
  $('permission').setAttribute('aria-label',permissionLabel);
  $('permission').title=permissionLabel;
  $('permission').classList.toggle('danger',permission==='full');
  const effortLabelForStrip=effort==='ultra'?'Ultra':effort==='persistent'?'persistent':(effort?effort.charAt(0).toUpperCase()+effort.slice(1):'');
  $('modelControl').innerHTML='<span class="model-name" title="'+escapeHTML(model)+'">'+escapeHTML(shortModelName(model))+'</span><span class="mono">'+escapeHTML(effortLabelForStrip)+'</span>'+icon('down');
  contextTokens=isHome?0:(current().contextTokens??(current().demo?256000:0));
  // 上下文 gauge：首页隐藏；真实会话 0 也可见，百分比优先读 bridge 写入的 contextDetails。
  let usedPercent=0;
  if(!isHome){
    if(current().demo)usedPercent=contextTokens/10000;
    else{
      const pct=contextPercent(current().contextDetails);
      usedPercent=Number.isFinite(pct)?pct:0;
    }
  }
  // PRD:176：加号/权限/上下文/模型/发送五项常驻——首页也显示上下文 gauge。
  // 用户 2026-12-05 裁定：新对话没有上下文，上下文 gauge 直接隐藏（不再显示空环/白饼）。
  $('context').hidden=isHome;
  $('context').innerHTML='<span class="ring" style="--used:'+Math.max(0,Math.min(100,Math.round(usedPercent*10)/10))+'%"></span>';
  const stats=changedFileStats(true);
  let goalChip='';
  if(!isHome){
    if(bridgeGoalSid()){
      const goal=currentGoalRecord(),status=goal?String(goal.status||'active'):'none';
      // 手写稿 P09：胶囊文案「Goal, 已 3h 15m」——英文标签 + 已前缀；秒级跳动保留
      //（计时器每秒刷新且 E2E 断言跳动，不按快照去秒）。
      const label={active:'Goal',draft:'Goal 待开始',paused:'Goal 已暂停',blocked:'Goal 已阻塞'}[status];
      const started=goalStartMs(goal);
      const elapsed=(status==='active'&&Number.isFinite(started))?'<span class="status-capsule-secondary"><small>'+t('已 {d}',{d:formatRunDuration(Date.now()-started)})+'</small></span>':'';
      if(label)goalChip=button('inspector','<span class="status-capsule-icon">'+icon('target')+'</span><span class="status-capsule-label">'+t(label)+'</span>'+elapsed,'goal','context-chip goal-chip');
      ensureGoalTicker();
    }else if(current().demo&&goalActive)goalChip=button('inspector','<span class="status-capsule-icon">'+icon('target')+'</span><span class="status-capsule-label">'+t(goalPaused?'Goal 已暂停':'Goal')+'</span>'+(goalPaused?'':'<span class="status-capsule-secondary"><small>已 3h 14m 35s</small></span>'),'goal','context-chip goal-chip');
  }
  // 2026-12-05 用户口径：开新对话时隐藏上下文条（没有上下文可显示）；
  // 工作区选择改为左对齐、常驻底部工具行，真正开始任务后才按需显示上下文/进度 chip。
  // 用户裁定：思考 token 不再占用输入框上方；它归入运行状态行（状态 · 用时 · 思考 tokens · 工具次数）。
  renderHomeWorkspaceControl();
  // 运行中的背景 shell 与子代理聚合成一枚「活跃」胶囊（ZCode Activity capsule）。
  // 后台 shell 列表由 /agents 在会话运行期间轮询写入；没有运行时干脆不渲染。
  const backgroundCount=Array.isArray(agentOverview.background)?agentOverview.background.length:0;
  const activeWorkCount=runningAgentCount()+backgroundCount;
  const activityChip=activeWorkCount?button('inspector','<span class="status-capsule-icon">'+icon('activity')+'</span><span class="status-capsule-label">'+t('活跃中')+'</span><span class="status-capsule-secondary">'+activeWorkCount+'</span>','agents','context-chip activity-chip',t('查看活跃的子代理与后台任务')):'';
  $('contextStrip').innerHTML=isHome?''
    : (stats.count?button('file','<span class="status-capsule-icon">'+icon('file')+'</span><span class="status-capsule-label">'+t('{n} 个文件',{n:stats.count})+'</span><span class="status-capsule-secondary"><span class="change-add">+'+stats.added+'</span><span class="change-del">−'+stats.removed+'</span></span>',stats.names[0],'context-chip change-chip'):'')+goalChip+activityChip;
}

// 首页工作区选择：放在输入框底部工具行最左侧（左对齐），不占用上下文条。
function renderHomeWorkspaceControl(){
  // 工作区选择器从工具栏挪到输入框上方的一行（用户 2026-12-14：挤在一起太窄）。
  // 只挪位置，id/class/data-do 都不变，菜单与快捷键照旧。
  const host=$('composerMeta');
  if(!host)return;
  let node=$('homeWorkspaceBtn');
  if(!isHome){
    if(node)node.remove();
    host.hidden=true;
    return;
  }
  if(!node){
    node=document.createElement('button');
    node.type='button';
    node.id='homeWorkspaceBtn';
    node.className='text-btn home-workspace';
    node.setAttribute('data-do','workspace');
    node.setAttribute('aria-label',t('选择工作区'));
    // 菜单开关状态：三角靠它翻转，读屏也会播报「已展开/已收起」。
    node.setAttribute('aria-expanded','false');
    node.setAttribute('aria-haspopup','menu');
    host.appendChild(node);
  }
  host.hidden=false;
  // 用户要的是「一个可点击展开的三角按钮」，不是气泡：三角由 CSS 画，
  // 展开时（aria-expanded=true）翻转朝下。
  node.innerHTML='<span class="ws-caret" aria-hidden="true"></span>'+
    '<span class="ws-name">'+escapeHTML(workspaceLabel(homeWorkspace))+'</span>';
  node.setAttribute('aria-label',t('选择工作区')+'：'+workspaceLabel(homeWorkspace));
}

// 真实 modify 步骤不带 diff：从 bridge 写入的 files（file.changed）里找差异，
// 键可能 是相对路径而步骤是绝对路径，按 record.path 再匹配一次。
function diffForStepFile(path){
  if(typeof path!=='string'||!path)return null;
  const direct=files[path];
  if(direct)return direct;
  for(const name in files){
    const record=files[name];
    if(record&&typeof record==='object'&&String(record.path||'')===path)return record;
  }
  return null;
}
function changedFileStats(latestRun=false){
  const session=current();
  const messages=(session.messages||[]).filter(message=>message.role==='assistant');
  const latest=messages.at(-1);
  const changes=new Map();
  const steps=[];
  if(session.demo&&(!latestRun||!latest))steps.push(...demoTools.filter(step=>step.diff).map(step=>({type:'tool',...step})));
  for(const message of messages){
    if(latestRun&&(latest.runId?message.runId!==latest.runId:message!==latest))continue;
    if(!Array.isArray(message.tools))continue;
    for(const step of message.tools){
      if(!step||step.type!=='tool')continue;
      // 真实会话的 modify 步骤不带 diff，差异由 bridge 从 file.changed 写入 files[path]；按需合并。
      const ownDiff=step.diff&&typeof (step.file||step.diff.path)==='string'?step.diff:null;
      const path=String(ownDiff?(step.file||step.diff.path):step.file);
      const diff=ownDiff?resolveStepDiff(step):diffForStepFile(path);
      if(!diff)continue;
      steps.push({type:'tool',file:path,diff});
    }
  }
  for(const step of steps){
    changes.set(step.file,step.diff);
  }
  const summary=traceStats(latestRun?steps:[...changes].map(([file,diff])=>({type:'tool',file,diff})));
  return {...summary,changes,names:[...changes.keys()]};
}
// Goal REST 接线：bridge 接管 send 后，当前非 demo 会话即可调 POST /api/sessions/{sid}/goal。
function bridgeGoalSid(){
  const session=current();
  if(isHome||!session||session.demo)return null;
  if(!(window.__budianApiBridge&&typeof window.send==='function'&&String(window.send).includes('bridgeSend')))return null;
  return session.id||null;
}
// 顶栏/浮窗的目标状态标签：真实会话读 session.goal.status，demo 沿用全局演示状态。
function goalStatusLabel(){
  const session=current();
  if(!session||session.demo) return t(goalActive?(goalPaused?'目标已暂停':'目标进行中'):'目标已结束');
  const goal=currentGoalRecord();
  const status=goal?String(goal.status||'active'):'none';
  return t({active:'目标进行中',draft:'目标待开始',paused:'目标已暂停',blocked:'目标已阻塞',completed:'目标已完成',deleted:'目标已结束'}[status]||'尚未设定目标');
}
function currentGoalRecord(){
  const session=current();
  if(!session||session.demo)return null;
  const goal=session.goal;
  return goal&&typeof goal==='object'?goal:null;
}
async function patchSession(id,body){
  if(!id)return false;
  try{
    const headers={'Content-Type':'application/json'};
    const res=await fetch('/api/sessions/'+encodeURIComponent(id),{method:'PATCH',headers,body:JSON.stringify(body)});
    if(!res.ok){const payload=await res.json().catch(()=>({}));toast(payload.detail||t('保存失败（HTTP {code}）',{code:res.status}));return false;}
    return true;
  }catch(error){toast(t('保存失败：无法连接后端'));return false;}
}
async function postGoalAction(action,text){
  const sid=bridgeGoalSid();
  if(!sid){toast(t('当前会话未连接后端，目标操作不可用'));return null;}
  const body=text===undefined?{action}:{action,text};
  try{
    const headers={'Content-Type':'application/json'};
    const response=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/goal',{method:'POST',headers,body:JSON.stringify(body)});
    let payload=null;
    try{payload=await response.json();}catch{}
    if(!response.ok){
      const detail=payload&&typeof payload.detail==='string'&&payload.detail?payload.detail:t('目标操作失败（HTTP {code}）',{code:response.status});
      toast(detail);
      return null;
    }
    // 不本地置位假状态：chip / 面板 / 浮窗刷新以 goal.updated 事件为准（bridge 已处理重渲染）。
    return payload;
  }catch(error){
    toast(t('目标操作失败：无法连接后端'));
    return null;
  }
}
function goalContents(){
  const session=current();
  if(bridgeGoalSid()||!session?.demo){
    const goal=currentGoalRecord();
    if(!goal)return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator"></span><span>'+t('当前目标')+'</span><strong>'+t('尚未设定')+'</strong></div><p class="goal-panel-text goal-panel-empty">'+t('还没有设定目标。设定后，代理会围绕目标持续工作。')+'</p><div class="goal-panel-actions"><button type="button" data-do="edit-goal" aria-label="'+t('设定目标')+'">'+icon('edit')+'<span>'+t('设定目标')+'</span></button></div></section>';
    const status=String(goal.status||'active');
    const stateLabels={active:'运行中',draft:'待开始',paused:'已暂停',completed:'已完成',blocked:'已阻塞',deleted:'已删除'};
    const stateClass=status==='active'?'running':status==='paused'?'paused':'ended';
    const text=goal?String(goal.text||''):'';
    const canEdit=status==='active'||status==='draft';
    const meta=status==='active'?t('目标自动续跑进行中'):status==='paused'?t('暂停中，可随时继续'):goal?t('目标{state}（{status}）',{state:t(stateLabels[status]||status),status:status}):t('还没有设定目标，点击“设定目标”开始。');
    return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator '+stateClass+'"></span><span>'+t('当前目标')+'</span><strong>'+(status==='none'?t('尚未设定'):escapeHTML(t(stateLabels[status]||status)))+'</strong></div><p class="goal-panel-text">'+escapeHTML(text||'')+'</p><div class="goal-panel-meta">'+icon('clock')+'<span>'+escapeHTML(meta)+'</span></div><div class="goal-panel-actions"><button type="button" data-do="edit-goal" aria-label="'+t('修改目标')+'">'+icon('edit')+'<span>'+(canEdit?t('修改'):t('设定目标'))+'</span></button>'+(status==='active'?'<button type="button" data-do="pause-goal" aria-label="'+t('暂停目标')+'">'+icon('pause')+'<span>'+t('暂停')+'</span></button>':'')+(status==='paused'?'<button type="button" data-do="pause-goal" aria-label="'+t('继续目标')+'">'+icon('play')+'<span>'+t('继续')+'</span></button>':'')+(goal&&status!=='deleted'&&status!=='completed'?'<button type="button" class="goal-remove-action" data-do="stop-goal" aria-label="'+t('结束目标')+'">'+icon('x')+'<span>'+t('结束')+'</span></button>':'')+'</div></section>';
  }
  const state=t(goalActive?(goalPaused?'已暂停':'运行中'):'已结束');
  const stateClass=goalActive?(goalPaused?'paused':'running'):'ended';
  return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator '+stateClass+'"></span><span>'+t('当前目标')+'</span><strong>'+state+'</strong></div><p class="goal-panel-text">'+escapeHTML(goalText)+'</p><div class="goal-panel-meta">'+icon('clock')+'<span>'+(goalActive?t(goalPaused?'已暂停':'运行 3h 14m 35s'):t('已从当前会话移除'))+'</span></div><div class="goal-panel-actions"><button type="button" data-do="edit-goal" aria-label="'+t('修改目标')+'">'+icon('edit')+'<span>'+(goalActive?t('修改'):t('设定目标'))+'</span></button>'+(goalActive?'<button type="button" data-do="pause-goal" aria-label="'+t(goalPaused?'继续目标':'暂停目标')+'">'+icon(goalPaused?'play':'pause')+'<span>'+t(goalPaused?'继续':'暂停')+'</span></button>':'')+(goalActive?'<button type="button" class="goal-remove-action" data-do="stop-goal" aria-label="'+t('结束目标')+'">'+icon('x')+'<span>'+t('结束')+'</span></button>':'')+'</div></section>';
}
function openSideDiff(name,step=null) {
  if(tab==='files'&&selectedFile===name&&selectedTraceDiff===step&&!$('app').classList.contains('hide-right')){
    $('app').classList.add('hide-right');updateDrawers();return;
  }
  selectedTraceDiff=step;selectedFile=name;textPreview=null;
  if(!openFiles.includes(name))openFiles.push(name);
  tab='files';$('app').classList.remove('hide-right');renderInspector();updateDrawers();
}
// 纯文本文件预览：GET /api/files（P5/P11 文档全文预览，不高亮）
let textPreview=null;
function openTextPreview(name,rawPath){
  const workspace=String(current()?.workspace||homeWorkspace||'');
  const sessionId=String(current()?.id||'');
  let target=String(rawPath||name||'');
  if(!target.startsWith('/')&&workspace.startsWith('/'))target=workspace.replace(/\/+$/,'')+'/'+target.replace(/^\/+/,'');
  selectedFile=name;selectedTraceDiff=null;
  const request={file:name,path:target,status:'loading',content:''};
  textPreview=request;
  tab='files';$('app').classList.remove('hide-right');
  renderInspector();updateDrawers();
  (async()=>{
    try{
      const headers={};
      const res=await fetch('/api/files?path='+encodeURIComponent(target),{headers});
      if(!res.ok)throw new Error('HTTP '+res.status);
      const text=await res.text();
      if(textPreview!==request||String(current()?.id||'')!==sessionId)return;
      // ≤400 行截断（P11）：超长文件只展示前 400 行并给出提示。
      const allLines=text===''?[]:text.split('\n');
      textPreview={file:name,path:target,status:'ready',lines:allLines.slice(0,400),totalLines:allLines.length,truncated:allLines.length>400};
    }catch(error){
      if(textPreview!==request||String(current()?.id||'')!==sessionId)return;
      textPreview={file:name,path:target,status:'error',content:''};
    }
    renderInspector();
  })();
}
function textPreviewHTML(){
  if(!textPreview)return '';
  const head='<div class="file-preview-head"><span class="diff-file-mark">'+icon('file')+'</span><span><strong>'+escapeHTML(textPreview.file)+'</strong><small>'+escapeHTML(textPreview.path)+'</small></span></div>';
  if(textPreview.status==='loading')return '<div class="file-preview">'+head+'<p class="quiet">'+t('正在读取文件…')+'</p></div>';
  if(textPreview.status==='error')return '<div class="file-preview">'+head+'<p class="quiet">'+t('无法读取该文件（可能已删除或不在工作区内）。')+'</p></div>';
  return '<div class="file-preview">'+head+'<pre class="file-preview-body">'+escapeHTML(Array.isArray(textPreview.lines)?textPreview.lines.join('\n'):'')+'</pre>'+(textPreview.truncated?'<p class="quiet">'+t('文件共 {n} 行，仅显示前 400 行。',{n:textPreview.totalLines})+'</p>':'')+'</div>';
}
// P11 文件面板的“读取过的文件”列表：真实会话工具步骤里带路径、又没有差异的文件。
// 图片扩展名与 bridge 的图片预览一致（bridge 截获 data-do="file" 走 /api/files 直出）。
const IMAGE_FILE_PATTERN=/\.(png|jpe?g|gif|webp)$/i;
function isImageFilePath(path){return IMAGE_FILE_PATTERN.test(String(path||'').split(/[?#]/)[0]);}
function collectPreviewFiles(excludeNames){
  const session=current();
  const excluded=excludeNames instanceof Set?excludeNames:new Set();
  if(!session||session.demo)return [];
  const seen=new Set();
  const out=[];
  for(const message of session.messages||[]){
    if(!Array.isArray(message&&message.tools))continue;
    for(const step of message.tools){
      if(!step||step.type!=='tool'||typeof step.file!=='string'||!step.file)continue;
      if(step.kind==='shell')continue;
      const label=String(step.label||'');
      if(label.startsWith('浏览 '))continue; // list_dir 是目录，不做文本预览
      if(seen.has(step.file)||excluded.has(step.file))continue;
      seen.add(step.file);
      if(!files[step.file])out.push(step.file);
    }
  }
  return out;
}
function filePreviewRow(path){
  const display=String(path).split('/').filter(Boolean).pop()||String(path);
  return button('file',icon('file')+'<span class="panel-name" title="'+escapeHTML(path)+'">'+escapeHTML(display)+'</span><span class="file-kind-hint">'+t(isImageFilePath(path)?'图片':'文本')+'</span>',path,'panel-row file-preview-row');
}
// 真实子代理线程：从子会话事件拉取（P11 右栏子代理回复/工具轨迹）
const agentThreads=new Map();
// 同源 REST 使用浏览器会话 cookie。
function apiFetchHeaders(extra){
  const headers={...(extra||{})};
  return headers;
}
// 活跃 run 推断：最后一个 run.started 未被同 run_id 的 completed/failed/cancelled 收尾。
function threadActiveRun(events){
  let active=null;
  for(const event of Array.isArray(events)?events:[]){
    const data=event&&typeof event.data==='object'&&event.data?event.data:{};
    const runId=typeof data.run_id==='string'?data.run_id:'';
    if(event.type==='run.started'&&runId)active={runId,startedAt:parseAgentTime(event.created_at)};
    else if(active&&runId&&active.runId===runId&&(event.type==='run.completed'||event.type==='run.failed'||event.type==='run.cancelled'||event.type==='run.interrupted'))active=null;
  }
  return active;
}
const AGENT_THREAD_POLL_MS=2500;
const AGENT_THREAD_RETRY_MAX_MS=30000;
let agentThreadTimer=null;
function agentThreadRetryDelay(failures){
  const count=Math.max(1,Number(failures)||1);
  return Math.min(AGENT_THREAD_RETRY_MAX_MS,AGENT_THREAD_POLL_MS*2**Math.min(count-1,4));
}
function agentThreadSignature(thread){
  if(!thread)return '';
  const run=thread.activeRun&&typeof thread.activeRun==='object'
    ?String(thread.activeRun.runId||'')+'@'+String(thread.activeRun.startedAt??'')
    :'';
  const messages=Array.isArray(thread.messages)?thread.messages:[];
  return [String(thread.status||''),String(thread.error||''),run,
    messages.map(message=>String(message&&message.role||'')+'\u0001'+String(message&&message.text||'')).join('\u0002')
  ].join('\u0003');
}
function agentThreadViewSignature(thread,agent){
  const view=agent&&typeof agent==='object'
    ?[String(agent.status||''),String(agent.name||''),String(agent.description||'')].join('\u0001')
    :'';
  return agentThreadSignature(thread)+'\u0004'+view;
}
const AGENT_THREAD_EVENT_PAGE_LIMIT=2000;
const AGENT_THREAD_EVENT_WINDOW=2000;
const AGENT_THREAD_EVENT_MAX_PAGES=10;
async function fetchAgentThreadEvents(agentId,headers){
  async function readPage(after){
    const url='/api/sessions/'+encodeURIComponent(agentId)+'/events?limit='+AGENT_THREAD_EVENT_PAGE_LIMIT+(after===null?'':'&after='+after);
    const res=await fetch(url,{headers});
    const payload=await res.json().catch(()=>({}));
    if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
    const events=Array.isArray(payload.events)?payload.events:[];
    const rawLastEventSeq=events.length?Number(events[events.length-1].seq):NaN;
    const rawLastSeq=Number(payload.last_seq);
    return {
      events,
      lastSeq:Number.isFinite(rawLastSeq)&&rawLastSeq>0?rawLastSeq:0,
      lastEventSeq:Number.isFinite(rawLastEventSeq)?rawLastEventSeq:NaN
    };
  }
  async function collectFrom(startAfter,firstPage){
    const events=[...firstPage.events];
    let lastSeq=firstPage.lastSeq;
    let cursor=firstPage.lastEventSeq;
    for(let page=1;page<AGENT_THREAD_EVENT_MAX_PAGES;page++){
      if(!Number.isFinite(cursor)||(lastSeq>0&&cursor>=lastSeq))break;
      const next=await readPage(cursor);
      if(!next.events.length)break;
      if(!Number.isFinite(next.lastEventSeq)||next.lastEventSeq<=cursor)break;
      events.push(...next.events);
      cursor=next.lastEventSeq;
      if(next.lastSeq>lastSeq)lastSeq=next.lastSeq;
    }
    return events;
  }
  const first=await readPage(null);
  let lastSeq=first.lastSeq||(Number.isFinite(first.lastEventSeq)?first.lastEventSeq:0);
  // 小会话直接顺序取全；长会话以 last_seq 定位有界尾部窗口（最新消息与终态都在窗口内）。
  if(!lastSeq||lastSeq<=AGENT_THREAD_EVENT_WINDOW)return collectFrom(0,first);
  const startAfter=Math.max(0,lastSeq-AGENT_THREAD_EVENT_WINDOW);
  const tailFirst=await readPage(startAfter);
  const firstSeq=tailFirst.events.length?Number(tailFirst.events[0].seq):NaN;
  // 服务端若忽略 after 返回了最早事件，不重复翻页，交由调用方按普通状态展示。
  if(Number.isFinite(firstSeq)&&firstSeq<=startAfter)return tailFirst.events;
  return collectFrom(startAfter,tailFirst);
}
function loadAgentThread(agentId,force=false){
  if(!agentId||String(agentId).indexOf('ses_')!==0)return;
  const previous=agentThreads.get(agentId);
  if(previous&&(previous.refreshing||previous.status==='loading'))return;
  if(previous&&!force&&previous.status!=='error')return;
  if(previous&&previous.status==='error'&&!force&&Date.now()<(previous.retryAt||0))return;
  // 刷新时保留已显示内容与状态，拉取完成整体替换，避免闪烁。
  const failures=previous&&Number(previous.failures)||0;
  const renderedSignature=previous&&previous.renderedSignature||'';
  const renderedAgentStatus=previous&&previous.renderedAgentStatus||'';
  agentThreads.set(agentId,{
    status:previous?previous.status:'loading',
    messages:previous&&Array.isArray(previous.messages)?previous.messages:[],
    activeRun:previous?previous.activeRun:null,
    error:previous?previous.error:'',
    refreshing:true,
    refreshedAt:Date.now(),
    failures,
    retryAt:previous&&Number(previous.retryAt)||0,
    renderedSignature,
    renderedAgentStatus
  });
  (async()=>{
    let record;
    try{
      const headers=apiFetchHeaders({Accept:'application/json'});
      const events=await fetchAgentThreadEvents(agentId,headers);
      const rows=[];
      for(const event of events){
        const data=event&&typeof event.data==='object'&&event.data?event.data:{};
        if(event.type==='user.message'&&data.text)rows.push({role:'user',text:String(data.text)});
        else if(event.type==='assistant.message'&&data.text)rows.push({role:'assistant',text:String(data.text)});
        else if(event.type==='tool.call')rows.push({role:'tool',text:t('调用工具 {name}',{name:String(data.name||t('工具'))})});
      }
      record={status:'ready',messages:rows,activeRun:threadActiveRun(events),error:'',refreshedAt:Date.now(),failures:0,retryAt:0,renderedSignature,renderedAgentStatus};
    }catch(error){
      const nextFailures=failures+1;
      const now=Date.now();
      record={status:'error',messages:previous&&Array.isArray(previous.messages)?previous.messages:[],activeRun:previous?previous.activeRun:null,error:String((error&&error.message)||''),refreshedAt:now,failures:nextFailures,retryAt:now+agentThreadRetryDelay(nextFailures),renderedSignature,renderedAgentStatus};
    }
    const latest=agentThreads.get(agentId);
    if(latest&&latest.refreshing){
      record.renderedSignature=latest.renderedSignature||'';
      record.renderedAgentStatus=latest.renderedAgentStatus||'';
    }
    agentThreads.set(agentId,record);
    if(String(selectedAgent)===String(agentId)&&tab==='agent'){
      const agent=selectedAgentRecord();
      if(record.renderedSignature!==agentThreadViewSignature(record,agent))renderInspector();
    }
    syncAgentThreadPolling();
  })();
}
function agentThreadHTML(agent){
  const agentId=agent.id||agent.agent_id;
  loadAgentThread(agentId);
  const thread=agentThreads.get(agentId)||{status:'loading',messages:[]};
  const statusLabel=t({running:'工作中',completed:'已完成',stopped:'已结束',failed:'已失败',killed:'已终止'}[agent.status]||agent.status);
  // 名册已收尾但事件里 run 未收尾（拉取早于完成）：冷却 15s 静默刷新一次。
  if(thread.status==='ready'&&thread.activeRun&&agent.status&&agent.status!=='running'&&!thread.refreshing&&Date.now()-(thread.refreshedAt||0)>15000)
    loadAgentThread(agentId,true);
  const rows=thread.messages.map(message=>
    message.role==='assistant'?'<div class="answer">'+answerInnerHTML(message.text)+'</div>'
    :message.role==='tool'?'<p class="quiet">'+escapeHTML(message.text)+'</p>'
    :'<div class="user-message">'+escapeHTML(message.text)+'</div>').join('');
  const html='<p class="quiet">'+escapeHTML(statusLabel)+(agent.description?' · '+escapeHTML(agent.description):'')+'</p>'+
    (thread.activeRun&&agent.status==='running'?'<p class="quiet agent-run-line"><span class="spinner" aria-hidden="true"></span>'+t('运行中')+(thread.activeRun.startedAt!==null?' <span data-agent-clock="'+thread.activeRun.startedAt+'">'+escapeHTML(formatRunDuration(Math.max(0,Date.now()-thread.activeRun.startedAt)))+'</span>':'')+'</p>':'')+
    (thread.status==='loading'?'<p class="quiet">'+t('正在读取子代理记录…')+'</p>'
    :thread.status==='error'?'<p class="quiet">'+(thread.error?t('无法读取子代理记录（{error}）。',{error:escapeHTML(thread.error)}):t('无法读取子代理记录。'))+'</p>'
    :rows||'<p class="quiet">'+t('子代理还没有消息。')+'</p>');
  const stored=agentThreads.get(agentId);
  if(stored){
    stored.renderedSignature=agentThreadViewSignature(thread,agent);
    stored.renderedAgentStatus=String(agent.status||'');
  }
  return html;
}
function agentThreadPollTarget(){
  if(tab!=='agent'||isHome||document.visibilityState==='hidden')return null;
  const app=$('app');
  if(app&&app.classList.contains('hide-right'))return null;
  const session=current();
  if(!session||session.demo||!session.id)return null;
  const agent=selectedAgentRecord();
  if(!agent)return null;
  const agentId=String(agent.id||agent.agent_id||'');
  if(agentId.indexOf('ses_')!==0)return null;
  return {agent,agentId,thread:agentThreads.get(agentId)};
}
function stopAgentThreadPolling(){
  if(agentThreadTimer){clearInterval(agentThreadTimer);agentThreadTimer=null;}
}
function agentThreadPollingNeeded(target){
  if(!target)return false;
  const {agent,thread}=target;
  if(!thread)return agent.status==='running';
  if(thread.refreshing||thread.status==='loading'||thread.status==='error')return true;
  if(agent.status==='running')return true;
  return Boolean(thread.activeRun);
}
function syncAgentThreadPolling(){
  const target=agentThreadPollTarget();
  if(!target||!agentThreadPollingNeeded(target)){stopAgentThreadPolling();return;}
  if(!agentThreadTimer)agentThreadTimer=setInterval(pollAgentThreadDetail,AGENT_THREAD_POLL_MS);
}
function pollAgentThreadDetail(){
  const target=agentThreadPollTarget();
  if(!target){stopAgentThreadPolling();return;}
  const {agent,agentId,thread}=target;
  if(!thread){
    if(agent.status==='running')loadAgentThread(agentId,true);
    syncAgentThreadPolling();
    return;
  }
  if(thread.refreshing||thread.status==='loading')return;
  const now=Date.now();
  if(thread.status==='error'){
    if(now>=(thread.retryAt||0))loadAgentThread(agentId,true);
    syncAgentThreadPolling();
    return;
  }
  const agentStatus=String(agent.status||'');
  const renderedStatus=String(thread.renderedAgentStatus||'');
  const finishedSinceRender=renderedStatus==='running'&&agentStatus!=='running';
  let shouldRefresh=false;
  if(agent.status==='running')shouldRefresh=true;
  else if(thread.activeRun)shouldRefresh=finishedSinceRender||now-(thread.refreshedAt||0)>=15000;
  if(shouldRefresh)loadAgentThread(agentId,true);
  else if(renderedStatus!==agentStatus&&thread.status==='ready')renderInspector();
  syncAgentThreadPolling();
}
function cssAttrValue(value){
  return String(value??'').replace(/\\/g,'\\\\').replace(/"/g,'\\"');
}
function captureAgentInspectorView(){
  if(tab!=='agent'&&tab!=='agents')return null;
  const body=$('inspectorBody');
  if(!body)return null;
  const thread=body.querySelector('.agent-thread');
  const input=body.querySelector('#agentForm [name="message"]');
  const active=document.activeElement;
  let focus=null;
  if(active&&body.contains(active)){
    if(active===input){
      focus={kind:'agent-message',start:Number.isInteger(active.selectionStart)?active.selectionStart:null,end:Number.isInteger(active.selectionEnd)?active.selectionEnd:null};
    }else{
      const doAttr=active.getAttribute&&active.getAttribute('data-do');
      if(doAttr)focus={kind:'attr',doAttr,value:active.getAttribute('data-value')};
      else if(active.id)focus={kind:'id',id:active.id};
    }
  }
  return {
    bodyTop:Number(body.scrollTop)||0,
    bodyLeft:Number(body.scrollLeft)||0,
    threadTop:thread?Number(thread.scrollTop)||0:0,
    threadLeft:thread?Number(thread.scrollLeft)||0:0,
    messageDraft:input&&typeof input.value==='string'?input.value:'',
    focus
  };
}
function restoreAgentInspectorView(view){
  if(!view)return;
  const body=$('inspectorBody');
  if(!body)return;
  const thread=body.querySelector('.agent-thread');
  if(thread){thread.scrollTop=view.threadTop;thread.scrollLeft=view.threadLeft;}
  body.scrollTop=view.bodyTop;body.scrollLeft=view.bodyLeft;
  const input=body.querySelector('#agentForm [name="message"]');
  if(input&&view.messageDraft&&input.value!==view.messageDraft)input.value=view.messageDraft;
  const focus=view.focus;
  if(!focus)return;
  let node=null;
  try{
    if(focus.kind==='agent-message')node=input;
    else if(focus.kind==='attr')node=body.querySelector('[data-do="'+cssAttrValue(focus.doAttr)+'"]'+(focus.value!==null?'[data-value="'+cssAttrValue(focus.value)+'"]':''));
    else if(focus.kind==='id')node=body.querySelector('#'+cssAttrValue(focus.id));
  }catch(error){node=null;}
  if(!node||typeof node.focus!=='function')return;
  try{node.focus({preventScroll:true});}catch(error){try{node.focus();}catch(_){}}
  if(focus.kind==='agent-message'&&node===input&&typeof node.setSelectionRange==='function'){
    const length=String(node.value||'').length;
    const start=Number.isInteger(focus.start)?Math.min(focus.start,length):length;
    const end=Number.isInteger(focus.end)?Math.min(focus.end,length):start;
    try{node.setSelectionRange(start,end);}catch(error){}
  }
}
function renderInspector() {
  const planItems=sessionPlanItems(),count=planItems.filter(item=>item.status==='completed').length;
  const session=current(),agents=collectCurrentAgents(),runningAgents=runningAgentCount();
  const fileStats=changedFileStats();
  const statusTab=tab==='agent'?'agents':tab;
  // ZCode 的胶囊按数据出现；Harness 保留一个「本轮状态」入口，使运行结束后仍能打开
  // 既有的合并状态面板。目标、文件变更、活跃子代理由输入框上方的独立胶囊承担，
  // 不在顶栏重复一枚万能 pill。
  const hasConversation=Array.isArray(session?.messages)&&session.messages.length>0;
  const hasActivity=!isHome&&(busy||planItems.length>0||hasConversation);
  const statusButton=document.querySelector('.top-task');
  statusButton.dataset.value='task';
  const triggerLabel=planItems.length?t('任务 {n}/{total}',{n:count,total:planItems.length}):(busy?t('工作中'):t('本轮状态'));
  const triggerHtml=planItems.length
    ? '<span class="status-capsule-label">'+t('To Do')+'</span><span class="status-capsule-secondary">'+count+'/'+planItems.length+'</span>'
    : '<span class="status-capsule-label">'+(busy?t('工作中'):t('本轮状态'))+'</span>';
  statusButton.querySelector('.top-task-label').innerHTML=triggerHtml;
  const capsuleIcon=statusButton.querySelector('.status-capsule-icon');
  if(capsuleIcon)capsuleIcon.innerHTML=icon(planItems.length&&count===planItems.length?'check':'list');
  statusButton.classList.toggle('is-complete',planItems.length>0&&count===planItems.length);
  statusButton.classList.toggle('is-running',busy||runningAgents>0||(Boolean(current()?.demo)&&goalActive&&!goalPaused));
  statusButton.classList.toggle('is-empty',!hasActivity);
  statusButton.setAttribute('aria-label',t('查看当前工作状态：{label}',{label:triggerLabel}));
  statusButton.setAttribute('aria-expanded',String(statusPreviewOpen));
  statusButton.title=t('查看当前工作状态');
  statusButton.hidden=!hasActivity;
  if(!hasActivity)statusPreviewOpen=false;
  renderStatusPreview(statusPreviewOpen?statusPreviewTarget:'task');
  const agent=selectedAgentRecord();
  if(tab==='agent'&&!agent)tab='agents';
  $('rightTitle').textContent=t('工作区');
  // 5 个真 tab + 「统计」按钮：统计打开的是浮窗（用户裁定），不是面板视图，
  // 所以它不能是 role="tab"（否则读屏会认为它选中但面板没换）。tablist 只包真 tab。
  const tabNames=[['task','list','To Do'],['goal','target',t('目标')],['agents','robot',t('子代理')],['files','file',t('文件')],['memory','brain',t('记忆')]];
  const tabsHTML=tabNames.map(([id,symbol,label])=>'<button type="button" class="inspector-tab" role="tab" id="panel-tab-'+id+'" data-do="inspector-tab" data-value="'+id+'" aria-controls="inspectorBody" aria-selected="'+(statusTab===id)+'" tabindex="'+(statusTab===id?'0':'-1')+'">'+icon(symbol)+'<span>'+label+'</span>'+(id==='agents'&&runningAgentCount()?'<small>'+runningAgentCount()+'</small>':'')+'</button>').join('');
  const statsButton='<button type="button" class="inspector-tab inspector-tab-action" data-do="stats-open" aria-haspopup="dialog" aria-label="'+t('统计浮窗')+'" title="'+t('统计浮窗')+'">'+icon('chart')+'<span>'+t('统计')+'</span></button>';
  $('inspectorTabs').hidden=false;
  $('inspectorTabs').removeAttribute('role');
  $('inspectorTabs').setAttribute('aria-label',t('工作区面板'));
  $('inspectorTabs').innerHTML='<div class="inspector-tablist" role="tablist" aria-label="'+t('工作区面板')+'">'+tabsHTML+'</div>'+statsButton;
  $('inspectorBody').setAttribute('role','tabpanel');
  $('inspectorBody').setAttribute('aria-labelledby','panel-tab-'+(statusTab==='agent'?'agents':statusTab));
  let html='';
  if(tab==='task') html=taskContents();
  if(tab==='files') {
    const stats=changedFileStats();
    const entries=selectedTraceDiff?[[selectedTraceDiff.file||selectedTraceDiff.diff.path,selectedTraceDiff.diff]]:[...stats.changes];
    const listedNames=new Set(entries.map(([name])=>String(name)));
    // P11：读取过、无差异的文件列在差异之后，点开走文本/图片预览。
    const previewPaths=collectPreviewFiles(listedNames);
    const previewRows=previewPaths.length?'<div class="files-preview-list"><div class="nav-label">'+t('读取过的文件')+'</div>'+previewPaths.map(filePreviewRow).join('')+'</div>':'';
    // 手写稿 P11：右栏文件标签「APP.PY ×」——打开的文件各自成标签，可点选、可关闭。
    const pathByName=new Map(previewPaths.map(p=>[String(p).split('/').filter(Boolean).pop(),p]));
    const openStrip='<div class="files-tab-strip">'+openFiles.map(name=>{
      const isActive=name===selectedFile;
      return '<div class="file-open-chip'+(isActive?' active':'')+'">'
        +'<button type="button" class="chip-select" data-do="select-file" data-value="'+escapeHTML(name)+'" title="'+escapeHTML(pathByName.get(name)||name)+'">'+escapeHTML(name)+'</button>'
        +'<button type="button" class="chip-close" data-do="close-file" data-value="'+escapeHTML(name)+'" aria-label="'+t('关闭文件')+' '+escapeHTML(name)+'">'+icon('x')+'</button>'
        +'</div>';
    }).join('')+'</div>';
    const hasFiles = Boolean(entries.length || previewPaths.length);
    const strip = hasFiles ? openStrip : '';
    if(textPreview&&!selectedTraceDiff) html=strip+textPreviewHTML()+previewRows;
    else html=strip+(entries.length?'<div class="files-diff-list">'+entries.map(([name,diff])=>renderFileDiff(name,'sidebar',diff)).join('')+'</div>':'')+previewRows+(hasFiles?'':'<div class="panel-empty">'+icon('file')+'<strong>'+t('还没有文件改动')+'</strong><span>'+t('代理读写文件后会出现在这里')+'</span></div>');
    if(!html)html='<div class="panel-empty">'+icon('file')+'<strong>'+t('还没有文件改动')+'</strong><span>'+t('文件差异会在任务执行后出现在这里。')+'</span></div>';
  }
  if(tab==='goal') html=goalContents();
  if(tab==='memory') html=memoryContents();
  if(tab==='agents') html=agentsContents();
  if(tab==='stats') {
    const usable=Boolean(session&&!session.demo&&session.id);
    html=usable?'<div class="session-stats-host" data-session-stats-host></div>'
      :'<div class="panel-empty">'+icon('clock')+'<strong>'+t('暂时只能查看真实会话的统计')+'</strong><span>'+t('发送消息后，这里会显示用时、上下文和 token 用量。')+'</span></div>';
  }
  if(tab==='agent') html='<div class="agent-thread"><button type="button" class="agent-back" data-do="inspector-tab" data-value="agents">'+icon('chevron')+t('全部子代理')+'</button>'+
    (session.demo?toolTrace('demo-agent')+'<p class="answer">好的，我来解决。</p>':agentThreadHTML(agent))+'</div>'+(session.demo?'<form id="agentForm" '+(agent.status==='running'?'':'hidden')+' class="agent-composer"><textarea name="message" aria-label="'+t('向子代理发送消息')+'" placeholder="'+t('输入提示…')+'" required></textarea><div class="composer-toolbar">'+button('kill-agent',t('停止'),undefined,'text-btn')+'<button class="send" aria-label="'+t('发送给子代理')+'">'+icon('send')+'</button></div></form>':agent.status==='running'?'<form id="agentForm" class="agent-composer"><textarea name="message" aria-label="'+t('向子代理发送消息')+'" placeholder="'+t('输入提示…')+'" required></textarea><div class="composer-toolbar">'+button('kill-agent',t('停止'),undefined,'text-btn')+'<button class="send" aria-label="'+t('发送给子代理')+'">'+icon('send')+'</button></div></form>':'');
  // 统计卡片自己维护 DOM 与 3s 轮询：整栏重绘时保留它，切走时才销毁。
  const keepStats=tab==='stats'&&sessionStatsView&&sessionStatsSession===String(session?.id)&&$('inspectorBody').contains(sessionStatsView.element);
  const agentView=captureAgentInspectorView();
  if(!keepStats)$('inspectorBody').innerHTML=html;
  if(agentView)restoreAgentInspectorView(agentView);
  syncAgentClock();
  syncAgentOverviewPolling();
  syncSessionStats();
  syncAgentThreadPolling();
}
function statusPreviewForChip(chip){
  if(!chip||!chip.classList)return 'task';
  if(chip.classList.contains('goal-chip'))return 'goal';
  if(chip.classList.contains('change-chip'))return 'file';
  if(chip.classList.contains('activity-chip'))return 'agents';
  return 'task';
}
function syncStatusPreviewClock(){
  if(statusPreviewOpen&&!statusPreviewClock){
    statusPreviewClock=setInterval(()=>{if(statusPreviewOpen)renderStatusPreview(statusPreviewTarget);},1000);
  }else if(!statusPreviewOpen&&statusPreviewClock){
    clearInterval(statusPreviewClock);statusPreviewClock=null;
  }
}
function renderStatusPreview(selected=statusPreviewTarget||'task'){
  const panel=$('statusPreview');if(!panel)return;
  const target=['task','file','goal','agents'].includes(selected)?selected:'task';
  statusPreviewTarget=target;
  const planItems=sessionPlanItems(),completed=planItems.filter(item=>item.status==='completed').length,session=current(),agents=collectCurrentAgents();
  const running=agents.filter(agent=>agent.status==='running');
  const background=Array.isArray(agentOverview.background)?agentOverview.background:[];
  const stats=changedFileStats();
  const liveGoal=Boolean(bridgeGoalSid());
  const demoGoal=Boolean(session?.demo);
  const elapsed=busy&&runStartedAt?formatRunDuration(Date.now()-runStartedAt):(demoGoal&&goalActive&&!goalPaused?t('3 小时 14 分 35 秒'):t('已就绪'));
  const nextPending=planItems.find(item=>item.status!=='completed');
  let goalValue,goalDetail,goalElapsed='';
  if(liveGoal){
    const goal=currentGoalRecord(),status=goal?String(goal.status||'active'):'none';
    goalValue=t({active:'正在推进',draft:'待开始',paused:'已暂停',blocked:'已阻塞'}[status]||'尚未设定');
    goalDetail=goal?String(goal.text||''):'';
    if(status==='active'){
      const started=goalStartMs(goal);
      if(Number.isFinite(started))goalElapsed=formatRunDuration(Math.max(0,Date.now()-started));
    }
  }else if(demoGoal){
    goalValue=t(goalActive?(goalPaused?'已暂停':'正在推进'):'尚未设定');
    goalDetail=goalText;
    if(goalActive&&!goalPaused)goalElapsed=t('3 小时 14 分 35 秒');
  }
  else{goalValue=t('尚未设定');goalDetail=t('设定目标后，代理会围绕目标持续推进');}
  const rows=[
    ['task','list',t('To Do 计划'),planItems.length?t('{done} / {total} 项完成',{done:completed,total:planItems.length}):t('暂无计划'),planItems.length?(nextPending&&nextPending.text?nextPending.text:t('所有计划项已完成')):t('输入 /plan 描述步骤，即可建立本轮任务清单'),],
    ['goal','target',t('当前目标'),goalValue,goalDetail],
    ['agents','robot',t('子代理'),(running.length?t('{n} 个运行中',{n:running.length}):agents.length?t('{n} 个已完成',{n:agents.length}):t('暂无子代理'))+(background.length?' · '+t('后台任务')+' '+background.length:''),running.map(agent=>{const started=parseAgentTime(agent.started_at);return agent.name+(started!==null?' · '+t('已运行 {d}',{d:formatRunDuration(Math.max(0,Date.now()-started))}):'');}).slice(0,2).join(' · ')||(background.length?background.slice(0,2).map(task=>task.label||task.command||t('后台命令')).join(' · '):t('需要并行处理时会显示在这里'))]
  ];
  let html;
  if(target==='goal'){
    html=statusPreviewHeader(t('当前目标'),goalValue,goalElapsed||(busy?elapsed:''))
      +'<div class="status-preview-detail"><small>'+escapeHTML(goalValue)+'</small>'+escapeHTML(goalDetail||t('尚未设定'))+'</div>'
      +'<button type="button" class="status-preview-open" data-do="status-open" data-value="goal">'+t('打开目标')+icon('chevron')+'</button>';
  }else if(target==='file'){
    const fileRows=stats.names.map(name=>{
      const diff=stats.changes.get(name)||{};
      const plus=lineCount(diff.plus),minus=lineCount(diff.minus);
      const base=String(name).split('/').filter(Boolean).pop()||String(name);
      return statusPreviewRow('file',name,name,'file',base,'+'+plus+' −'+minus,String(diff.path||name),'');
    }).join('');
    html=statusPreviewHeader(t('本轮文件'),stats.count?t('{n} 个文件',{n:stats.count})+' · +'+stats.added+' −'+stats.removed+' '+t('行'):t('还没有文件改动'),busy?elapsed:'')
      +(fileRows?'<div class="status-preview-list">'+fileRows+'</div>':'<div class="status-preview-empty">'+t('还没有文件改动')+'</div>')
      +'<button type="button" class="status-preview-open" data-do="status-open" data-value="files">'+t('打开文件')+icon('chevron')+'</button>';
  }else if(target==='agents'){
    const liveAgents=Array.isArray(agentOverview.agents)&&agentOverview.agents.length?agentOverview.agents:agents;
    const runningCount=liveAgents.filter(agent=>normalizeAgentStatus(agent.status)==='running').length;
    const agentRows=liveAgents.map(agent=>{
      const id=String(agent.agent_id??agent.id??agent.name??'');
      const status=normalizeAgentStatus(agent.status);
      const statusLabel=t({running:'运行中',completed:'已完成',failed:'已失败',killed:'已终止'}[status]||'子代理');
      const started=parseAgentTime(agent.started_at);
      const duration=started!==null?formatRunDuration(Math.max(0,Date.now()-started)):(Number.isFinite(Number(agent.elapsed_ms))?formatRunDuration(Math.max(0,Number(agent.elapsed_ms))):'');
      const title=String(agent.name||agent.description||id||t('子代理'));
      const detail=String(agent.description&&agent.description!==title?agent.description:'');
      return statusPreviewRow('status-open','agents',id,'robot',title,statusLabel+(duration?' · '+duration:''),detail,'');
    }).join('');
    const backgroundRows=background.map((task,index)=>{
      const started=parseAgentTime(task.started_at);
      const duration=started!==null?formatRunDuration(Math.max(0,Date.now()-started)):(Number.isFinite(Number(task.elapsed_ms))?formatRunDuration(Math.max(0,Number(task.elapsed_ms))):'');
      const command=String(task.command||task.label||t('后台命令'));
      const cwd=String(task.cwd||'');
      return statusPreviewRow('status-open','agents',String(task.id||task.shell_id||('bg-'+index)),'activity',command,t('运行中')+(duration?' · '+duration:''),cwd,'');
    }).join('');
    const subtitle=(runningCount?t('{n} 个运行中',{n:runningCount}):liveAgents.length?t('{n} 个已完成',{n:liveAgents.length}):t('暂无子代理'))+(background.length?' · '+t('后台任务')+' '+background.length:'');
    const body=agentRows+backgroundRows;
    html=statusPreviewHeader(t('活跃中'),subtitle,busy?elapsed:'')
      +(body?'<div class="status-preview-list">'+body+'</div>':'<div class="status-preview-empty">'+t('没有运行中的子代理或后台任务')+'</div>')
      +'<button type="button" class="status-preview-open" data-do="status-open" data-value="agents">'+t('打开子代理')+icon('chevron')+'</button>';
  }else{
    html=statusPreviewHeader(busy?t('工作中'):t('本轮状态'),busy?t('正在处理当前请求'):t('点击状态项打开右侧工作区'),elapsed)
      +'<div class="status-preview-list">'+rows.map(([id,symbol,title,value,detail])=>statusPreviewRow('status-open',id,id,symbol,title,value,detail,target)).join('')+'</div>'
      +(stats.count?'<div class="status-preview-files"><span>'+icon('file')+' '+t('{n} 个文件',{n:stats.count})+'</span><span><b>+'+stats.added+'</b> <i>−'+stats.removed+'</i> '+t('行')+'</span></div>':'')
      +'<button type="button" class="status-preview-open" data-do="status-open" data-value="task">'+t('打开右侧栏')+icon('chevron')+'</button>';
  }
  panel.innerHTML=html;
  panel.dataset.preview=target;
  panel.hidden=!statusPreviewOpen;
  syncStatusPreviewClock();
}
function statusPreviewHeader(title,subtitle,time){
  return '<div class="status-preview-head"><span class="status-preview-title"><strong>'+escapeHTML(String(title||''))+'</strong><small>'+escapeHTML(String(subtitle||''))+'</small></span><span class="status-preview-time">'+escapeHTML(String(time||''))+'</span></div>';
}
function statusPreviewRow(action,value,id,symbol,title,valueText,detail,selected){
  return '<button type="button" class="status-preview-row'+(selected===id?' selected':'')+'" data-do="'+action+'" data-value="'+escapeHTML(String(value))+'">'
    +'<span class="status-preview-icon">'+icon(symbol)+'</span>'
    +'<span class="status-preview-copy"><strong>'+escapeHTML(String(title||''))+'<small>'+escapeHTML(String(valueText||''))+'</small></strong><span>'+escapeHTML(String(detail||''))+'</span></span>'
    +'<span class="status-preview-arrow">'+icon('chevron')+'</span></button>';
}
function closeStatusPreview(){statusPreviewOpen=false;statusHoverChip=null;clearTimeout(statusHoverTimer);renderStatusPreview();document.querySelector('.top-task')?.setAttribute('aria-expanded','false');}
const demoPlanTexts=['阅读工作区约定','搭建会话与输入框','完成任务与文件预览','检查交互'];
// 任务清单以当前会话为准：demo 会话沿用演示数据；真实会话读 bridge 写入的 session.plan（{id,text,status}）。
function sessionPlanItems() {
  const session=current();
  if(session?.demo)return demoPlanTexts.map((text,index)=>({id:'demo-'+index,text,status:tasks[index]?'completed':'pending'}));
  const plan=Array.isArray(session?.plan)?session.plan:[];
  return plan.map((item,index)=>({id:String(item?.id??index),text:String(item?.text??''),status:item?.status==='completed'?'completed':'pending'}));
}
function taskContents() {
  const items=sessionPlanItems();
  if(!items.length)return '<div class="panel-empty">'+icon('list')+'<strong>'+t('当前没有 To Do 计划')+'</strong><span>'+t('输入 /plan 描述步骤，即可建立本轮任务清单。')+'</span>'+button('revise-plan',t('创建计划'),undefined,'panel-empty-action')+'</div>';
  const completed=items.filter(item=>item.status==='completed').length,total=items.length;
  return '<section class="todo-panel"><div class="todo-summary"><div><span>'+t('本轮计划')+'</span><strong>To Do</strong></div><span class="todo-count">'+completed+' / '+total+'</span></div><div class="todo-progress" role="progressbar" aria-label="'+t('计划完成度')+'" aria-valuemin="0" aria-valuemax="'+total+'" aria-valuenow="'+completed+'"><span style="width:'+Math.round(completed/total*100)+'%"></span></div><div class="checklist">'+items.map((item,index)=>'<label><input type="checkbox" data-task="'+index+'" '+(item.status==='completed'?'checked':'')+'><span>'+escapeHTML(item.text||t('未命名计划项'))+'</span></label>').join('')+'</div><div class="todo-plan-link">'+button('file',icon('file')+'<span>'+t('打开 plan.md')+'</span>'+icon('chevron'),'plan.md','panel-row')+'</div></section>';
}

const SESSION_MEMORY_LIMITS={user_instruction:750,session_rules:500,experience_items:12,experience_item:300,experience_total:1200};
function resetSessionMemory(){memoryRequestGeneration++;sessionMemory={sessionId:null,status:'idle',data:null,error:'',saving:'',notice:'',drafts:null,generation:memoryRequestGeneration};}
function sessionMemorySid(){
  const session=current();
  return session&&!session.demo&&session.id?String(session.id):null;
}
function sessionMemoryDrafts(data){
  const directives=data&&data.directives?data.directives:{};
  const entries=data&&data.experience&&Array.isArray(data.experience.entries)?data.experience.entries:[];
  return {
    user_instruction:String(directives.user_instruction||''),
    session_rules:String(directives.session_rules||''),
    experience:entries.join('\n'),
  };
}
function memoryExperienceStats(text){
  const lines=String(text||'').split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
  const items=[...new Set(lines)];
  return {
    count:lines.length,
    items,
    total:items.reduce((sum,item)=>sum+item.length,0),
    max:items.reduce((value,item)=>Math.max(value,item.length),0),
  };
}
function ensureSessionMemory(sid,force=false){
  if(!sid)return;
  if(!force&&sessionMemory.sessionId===sid&&(sessionMemory.status==='loading'||sessionMemory.status==='ready'))return;
  const same=sessionMemory.sessionId===sid;
  const generation=++memoryRequestGeneration;
  sessionMemory={
    sessionId:sid,status:'loading',data:same?sessionMemory.data:null,error:'',saving:'',
    notice:'',drafts:same?sessionMemory.drafts:null,generation,
  };
  if(tab==='memory'&&sessionMemorySid()===sid)setTimeout(()=>{if(tab==='memory'&&sessionMemorySid()===sid&&sessionMemory.generation===generation)renderInspector();},0);
  (async()=>{
    try{
      const headers={Accept:'application/json'};
      const [dres,eres]=await Promise.all([
        fetch('/api/sessions/'+encodeURIComponent(sid)+'/directives',{headers}),
        fetch('/api/sessions/'+encodeURIComponent(sid)+'/experience',{headers}),
      ]);
      const [dbody,ebody]=await Promise.all([dres.json().catch(()=>({})),eres.json().catch(()=>({}))]);
      if(!dres.ok)throw new Error(dbody.detail||('HTTP '+dres.status));
      if(!eres.ok)throw new Error(ebody.detail||('HTTP '+eres.status));
      if(sessionMemory.sessionId!==sid||sessionMemory.generation!==generation||sessionMemorySid()!==sid)return;
      const data={directives:dbody,experience:ebody};
      sessionMemory={...sessionMemory,status:'ready',data,error:'',drafts:sessionMemoryDrafts(data)};
    }catch(error){
      if(sessionMemory.sessionId!==sid||sessionMemory.generation!==generation||sessionMemorySid()!==sid)return;
      sessionMemory={...sessionMemory,status:'error',error:String((error&&error.message)||error||'')};
    }
    if(tab==='memory'&&sessionMemorySid()===sid)renderInspector();
  })();
}
function updateMemoryCounter(id){
  const drafts=sessionMemory.drafts;
  if(!drafts)return;
  const field=id==='memoryInstruction'?'user_instruction':id==='memoryRules'?'session_rules':id==='memoryExperience'?'experience':null;
  if(!field)return;
  const key=id==='memoryInstruction'?'instruction':id==='memoryRules'?'rules':'experience';
  const node=document.querySelector('[data-memory-count="'+key+'"]');
  if(!node)return;
  if(key==='instruction')node.textContent=drafts.user_instruction.length+' / '+SESSION_MEMORY_LIMITS.user_instruction;
  else if(key==='rules')node.textContent=drafts.session_rules.length+' / '+SESSION_MEMORY_LIMITS.session_rules;
  else {
    const stats=memoryExperienceStats(drafts.experience);
    node.textContent=stats.items.length+' / '+SESSION_MEMORY_LIMITS.experience_items+' 条 · 总计 '+stats.total+' / '+SESSION_MEMORY_LIMITS.experience_total+' 字';
  }
}
function updateMemoryDraft(target){
  if(!target||!sessionMemory.drafts)return;
  const field=target.id==='memoryInstruction'?'user_instruction':target.id==='memoryRules'?'session_rules':target.id==='memoryExperience'?'experience':null;
  if(!field)return;
  sessionMemory.drafts[field]=String(target.value==null?'':target.value);
  sessionMemory.notice='';
  sessionMemory.error='';
  sessionMemory.unsaved=false;
  updateMemoryCounter(target.id);
}
async function saveSessionMemory(kind,clear){
  const sid=sessionMemorySid();
  if(!sid||!sessionMemory.drafts||sessionMemory.saving||sessionMemory.sessionId!==sid)return;
  const drafts=sessionMemory.drafts;
  // 提交瞬间的快照：保存期间用户继续编辑的字段不能在成功回包时被旧值覆盖。
  const submitted={user_instruction:String(drafts.user_instruction??''),session_rules:String(drafts.session_rules??''),experience:String(drafts.experience??'')};
  const generation=Number(sessionMemory.generation||0);
  let url,body,notice;
  if(kind==='directives'){
    if(!clear&&(drafts.user_instruction.length>SESSION_MEMORY_LIMITS.user_instruction||drafts.session_rules.length>SESSION_MEMORY_LIMITS.session_rules)){
      sessionMemory.error=t('指令超出长度限制');
      if(tab==='memory')renderInspector();
      return;
    }
    body={user_instruction:clear?'':drafts.user_instruction,session_rules:clear?'':drafts.session_rules};
    url='/api/sessions/'+encodeURIComponent(sid)+'/directives';
    notice=clear?t('已清空当前会话指令'):t('已保存当前会话指令');
  }else{
    const stats=memoryExperienceStats(drafts.experience);
    if(!clear&&(stats.items.length>SESSION_MEMORY_LIMITS.experience_items||stats.max>SESSION_MEMORY_LIMITS.experience_item||stats.total>SESSION_MEMORY_LIMITS.experience_total)){
      sessionMemory.error=t('经验超出限制：最多 12 条，单条 300 字，总计 1200 字');
      if(tab==='memory')renderInspector();
      return;
    }
    body={entries:clear?[]:stats.items};
    url='/api/sessions/'+encodeURIComponent(sid)+'/experience';
    notice=clear?t('已清空当前会话经验'):t('已保存当前会话经验');
  }
  sessionMemory.saving=kind;sessionMemory.notice='';sessionMemory.error='';
  if(tab==='memory')renderInspector();
  try{
    const res=await fetch(url,{method:'PUT',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify(body)});
    const payload=await res.json().catch(()=>({}));
    if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
    if(sessionMemory.sessionId!==sid||sessionMemory.generation!==generation||sessionMemorySid()!==sid)return;
    const nextDrafts={...sessionMemory.drafts};
    let pending=false;
    if(kind==='directives'){
      sessionMemory.data={...sessionMemory.data,directives:payload};
      if(String(nextDrafts.user_instruction??'')===submitted.user_instruction)nextDrafts.user_instruction=String(payload.user_instruction||'');
      else pending=true;
      if(String(nextDrafts.session_rules??'')===submitted.session_rules)nextDrafts.session_rules=String(payload.session_rules||'');
      else pending=true;
    }else{
      sessionMemory.data={...sessionMemory.data,experience:payload};
      if(String(nextDrafts.experience??'')===submitted.experience)nextDrafts.experience=(Array.isArray(payload.entries)?payload.entries:[]).join('\n');
      else pending=true;
    }
    sessionMemory.drafts=nextDrafts;
    sessionMemory.saving='';sessionMemory.unsaved=pending;
    sessionMemory.notice=pending?notice+' · '+t('保存期间的新输入尚未保存'):notice;
    if(tab==='memory')renderInspector();
    toast(notice);
  }catch(error){
    if(sessionMemory.sessionId!==sid||sessionMemory.generation!==generation||sessionMemorySid()!==sid)return;
    sessionMemory.saving='';
    sessionMemory.error=String((error&&error.message)||error||t('保存失败'));
    if(tab==='memory')renderInspector();
  }
}
function reloadLabel(){
  return typeof window!=='undefined'&&typeof window.budianLang==='function'&&window.budianLang()==='en'
    ?t('重新加载')
    :t('重新读取');
}
function providerDisableLabel(){
  return typeof window!=='undefined'&&typeof window.budianLang==='function'&&window.budianLang()==='en'
    ?t('禁用')
    :t('关闭');
}
function memoryContents(){
  const sid=sessionMemorySid();
  if(!sid)return '<div class="panel-empty">'+icon('brain')+'<strong>'+t('会话记忆仅对真实会话可用')+'</strong><span>'+t('打开一个真实会话后，可在这里查看和编辑当前会话的指令与经验。')+'</span></div>';
  if(sessionMemory.sessionId!==sid)ensureSessionMemory(sid);
  if(sessionMemory.sessionId!==sid||(sessionMemory.status==='loading'&&!sessionMemory.data))return '<div class="memory-panel"><p class="quiet">'+t('正在读取会话记忆…')+'</p></div>';
  if(sessionMemory.status==='error'&&!sessionMemory.data)return '<div class="memory-panel"><div class="panel-empty">'+icon('alert')+'<strong>'+t('读取会话记忆失败')+'</strong><span>'+escapeHTML(sessionMemory.error||'')+'</span>'+button('memory-refresh',reloadLabel(),undefined,'panel-empty-action')+'</div></div>';
  const drafts=sessionMemory.drafts||sessionMemoryDrafts(sessionMemory.data);
  const saving=Boolean(sessionMemory.saving);
  const notice=sessionMemory.notice?'<p class="memory-notice" role="status">'+escapeHTML(sessionMemory.notice)+'</p>':'';
  const error=sessionMemory.error?'<p class="memory-error" role="alert">'+escapeHTML(sessionMemory.error)+'</p>':'';
  const stats=memoryExperienceStats(drafts.experience);
  return '<section class="memory-panel" aria-label="'+t('当前会话记忆')+'">'
    +'<div class="memory-head"><span class="memory-scope">'+icon('brain')+'<span>'+t('仅当前会话')+'</span></span><button type="button" class="text-btn" data-do="memory-refresh">'+reloadLabel()+'</button></div>'
    +notice+error
    +'<section class="memory-section"><div class="memory-section-head"><strong>'+t('当前指令')+'</strong><small>'+t('对当前会话生效')+'</small></div>'
    +'<label class="memory-field">'+t('用户指令')+'<textarea id="memoryInstruction" maxlength="'+SESSION_MEMORY_LIMITS.user_instruction+'" rows="3" placeholder="'+escapeHTML(t('当前想完成什么、最新要求…'))+'">'+escapeHTML(drafts.user_instruction)+'</textarea><span class="memory-counter" data-memory-count="instruction">'+drafts.user_instruction.length+' / '+SESSION_MEMORY_LIMITS.user_instruction+'</span></label>'
    +'<label class="memory-field">'+t('会话规则')+'<textarea id="memoryRules" maxlength="'+SESSION_MEMORY_LIMITS.session_rules+'" rows="3" placeholder="'+escapeHTML(t('只适用于当前会话的规则…'))+'">'+escapeHTML(drafts.session_rules)+'</textarea><span class="memory-counter" data-memory-count="rules">'+drafts.session_rules.length+' / '+SESSION_MEMORY_LIMITS.session_rules+'</span></label>'
    +'<div class="memory-actions"><button type="button" class="primary" data-do="memory-save-directives" '+(saving?'disabled':'')+'>'+t(saving==='directives'?'保存中…':'保存指令')+'</button><button type="button" class="secondary" data-do="memory-clear-directives" '+(saving?'disabled':'')+'>'+t('清空指令')+'</button></div></section>'
    +'<section class="memory-section"><div class="memory-section-head"><strong>'+t('会话经验')+'</strong><small>'+t('可复用结论，每行一条')+'</small></div>'
    +'<label class="memory-field">'+t('经验列表')+'<textarea id="memoryExperience" rows="6" placeholder="'+escapeHTML(t('一行一条经验…'))+'">'+escapeHTML(drafts.experience)+'</textarea><span class="memory-counter" data-memory-count="experience">'+stats.items.length+' / '+SESSION_MEMORY_LIMITS.experience_items+' 条 · 总计 '+stats.total+' / '+SESSION_MEMORY_LIMITS.experience_total+' 字</span></label>'
    +'<p class="memory-hint">'+t('最多 12 条，单条 300 字，总计 1200 字；保存时按完整列表替换。')+'</p>'
    +'<div class="memory-actions"><button type="button" class="primary" data-do="memory-save-experience" '+(saving?'disabled':'')+'>'+t(saving==='experience'?'保存中…':'保存经验')+'</button><button type="button" class="secondary" data-do="memory-clear-experience" '+(saving?'disabled':'')+'>'+t('清空经验')+'</button></div></section></section>';
}

function fileRow(name) { const f=files[name];return button('file',icon('file')+'<span class="panel-name">'+escapeHTML(name)+'</span><span class="diff-count"><span class="add">+'+f.plus+'</span><span class="del">−'+f.minus+'</span></span>',name,'panel-row'); }
// 活跃子代理与后台 shell 的运行时快照。数据来自新增的
// GET /api/sessions/{id}/agents（runtime 从既有 runs/usage 与 ShellManager 汇总）。
async function loadAgentOverview(force=false){
  const session=current();
  if(!session||session.demo||!session.id)return;
  if(!force&&Date.now()-agentOverview.at<1800)return;
  try{
    const res=await fetch('/api/sessions/'+encodeURIComponent(session.id)+'/agents',{headers:{Accept:'application/json'}});
    if(!res.ok)return;
    const data=await res.json();
    if(current()!==session)return;
    const agents=Array.isArray(data.agents)?data.agents:[];
    const background=Array.isArray(data.background)?data.background:[];
    const signature=JSON.stringify([agents,background]);
    const changed=agentOverview.signature!==signature;
    agentOverview={
      agents,
      background,
      at:Date.now(),
      signature,
    };
    // 数据没变化不重绘：避免 2.5s 轮询把读屏/键盘焦点与滚动位置重置。
    if(tab==='agents'&&changed)renderInspector();
    if(!isHome)renderStrip();
  }catch{}
}
function syncAgentOverviewPolling(){
  const session=current();
  // 对话页可见时持续刷新：输入框上方的「活跃」胶囊同时汇总子代理与后台 shell，
  // 不能只在右栏选中 agents 时才取数（ZCode 的 Activity capsule 常驻输入区上方）。
  const active=!isHome&&document.visibilityState!=='hidden'&&session&&!session.demo&&Boolean(session.id);
  if(active&&!agentOverviewTimer)agentOverviewTimer=setInterval(()=>loadAgentOverview(true),2500);
  if(!active&&agentOverviewTimer){clearInterval(agentOverviewTimer);agentOverviewTimer=null;}
  if(active)loadAgentOverview(false);
}
function agentClockMarkup(startedAt,elapsedMs){
  const parsed=Date.parse(String(startedAt||''));
  const fallback=Number.isFinite(elapsedMs)?formatRunDuration(Math.max(0,elapsedMs)):'';
  if(!Number.isFinite(parsed))return escapeHTML(fallback);
  return '<span data-agent-clock="'+parsed+'">'+escapeHTML(formatRunDuration(Math.max(0,Date.now()-parsed)))+'</span>';
}
function runtimeTokenBits(usage){
  const value=usage&&typeof usage==='object'?usage:{};
  const input=Number(value.input_tokens)||0,output=Number(value.output_tokens)||0,cached=Number(value.cached_tokens)||0;
  const rate=Number(value.cache_hit_rate)||0;
  return [
    '<span class="agent-runtime-stat">'+t('输入 {n}',{n:formatTokenCount(input)})+'</span>',
    '<span class="agent-runtime-stat">'+t('输出 {n}',{n:formatTokenCount(output)})+'</span>',
    '<span class="agent-runtime-stat">'+t('缓存 {n}',{n:formatTokenCount(cached)})+(rate>0?' · '+Math.round(rate*100)+'%':'')+'</span>'
  ].join('');
}
function runtimeAgentRow(agent){
  const status=normalizeAgentStatus(agent.status)||'running';
  const label={running:'运行中',idle:'空闲',completed:'已完成',failed:'已失败',killed:'已终止'}[status]||status;
  const id=agent.agent_id||agent.id||agent.name;
  const elapsed=Number(agent.elapsed_ms);
  return '<button type="button" class="agent-runtime-row" data-do="agent" data-value="'+escapeHTML(id)+'" title="'+escapeHTML(agent.description||agent.name||'')+'">'
    +'<span class="agent-runtime-head"><span class="budian" aria-hidden="true"></span><span class="agent-runtime-name">'+escapeHTML(agent.name||agent.description||id)+'</span><span class="agent-runtime-state '+status+'">'+escapeHTML(t(label))+'</span></span>'
    +'<span class="agent-runtime-meta"><span class="agent-runtime-clock">'+t('已运行 {d}',{d:agentClockMarkup(agent.started_at,elapsed)})+'</span>'+runtimeTokenBits(agent.usage)+'</span>'
    +'</button>';
}
function runtimeBackgroundRow(task){
  const command=String(task.command||task.label||'');
  const cwd=String(task.cwd||'');
  return '<div class="agent-runtime-row background" title="'+escapeHTML(command+(cwd?'\n'+cwd:''))+'">'
    +'<span class="agent-runtime-head"><span class="agent-runtime-cmd">'+escapeHTML(command||t('后台命令'))+'</span><span class="agent-runtime-state running">'+escapeHTML(t('运行中'))+'</span></span>'
    +'<span class="agent-runtime-meta"><span class="agent-runtime-clock">'+t('已运行 {d}',{d:agentClockMarkup(task.started_at,task.elapsed_ms)})+'</span>'+(cwd?'<span class="agent-runtime-cwd">'+escapeHTML(cwd)+'</span>':'')+'</span>'
    +'</div>';
}
function agentsContents(){
  const session=current();
  const fallback=collectCurrentAgents().filter(agent=>normalizeAgentStatus(agent.status)==='running');
  if(session&&session.demo){
    // Demo has no backend; keep the existing event roster so the tab still demonstrates the layout.
    if(!fallback.length)return '<div class="panel-empty">'+icon('robot')+'<strong>'+t('没有运行中的子代理')+'</strong><span>'+t('子代理启动后会出现在这里；已结束的子代理仍在主对话的启动行里可点开查看。')+'</span></div>';
    return '<div class="inspector-agent-list">'+agentLaunches(fallback)+'</div>';
  }
  const agents=Array.isArray(agentOverview.agents)?agentOverview.agents:[];
  const background=Array.isArray(agentOverview.background)?agentOverview.background:[];
  // Endpoint not reached yet / older host: fall back to the event roster rather than an empty panel.
  const rows=agents.length?agents.map(runtimeAgentRow).join(''):agentLaunches(fallback);
  const running=agents.filter(agent=>normalizeAgentStatus(agent.status)==='running').length||fallback.length;
  const backgroundRows=background.map(runtimeBackgroundRow).join('');
  if(!rows&&!backgroundRows)return '<div class="panel-empty">'+icon('robot')+'<strong>'+t('没有运行中的子代理或后台任务')+'</strong><span>'+t('子代理与后台任务会显示在这里。')+'</span></div>';
  const agentSection=rows?'<section class="runtime-section" aria-label="'+escapeHTML(t('子代理'))+'"><div class="runtime-section-title"><span>'+t('子代理')+'</span><small>'+(agents.length||running)+'</small></div><div class="agent-runtime-list">'+rows+'</div></section>':'';
  const bgSection=backgroundRows?'<section class="runtime-section" aria-label="'+escapeHTML(t('后台任务'))+'"><div class="runtime-section-title"><span>'+t('后台任务')+'</span><small>'+background.length+'</small></div><div class="agent-runtime-list">'+backgroundRows+'</div></section>':'';
  return agentSection+bgSection;
}
function runningAgentCount() {
  const ids=new Set();
  for(const agent of collectCurrentAgents()){
    if(normalizeAgentStatus(agent.status)==='running')ids.add(String(agent.id||agent.agent_id||agent.name));
  }
  for(const agent of agentOverview.agents||[]){
    if(normalizeAgentStatus(agent.status)==='running')ids.add(String(agent.agent_id||agent.id||agent.name));
  }
  return ids.size;
}
function sessionStatsVisible(){
  return tab==='stats'&&document.visibilityState!=='hidden'&&!$('app').classList.contains('hide-right')&&Boolean(sessionStatsView&&sessionStatsView.element&&sessionStatsView.element.isConnected);
}
function stopSessionStatsPolling(){
  if(sessionStatsTimer){clearInterval(sessionStatsTimer);sessionStatsTimer=null;}
}
function destroySessionStats(){
  stopSessionStatsPolling();
  if(sessionStatsView&&typeof sessionStatsView.destroy==='function')sessionStatsView.destroy();
  sessionStatsView=null;sessionStatsSession=null;
}
function startSessionStatsPolling(){
  if(sessionStatsTimer)return;
  sessionStatsTimer=setInterval(()=>{
    if(!sessionStatsVisible()){stopSessionStatsPolling();return;}
    sessionStatsView.refresh();
  },3000);
}
// 切到统计 tab 时挂载并拉一次；整栏重绘不重复挂载，只有会话/容器变化才重建。
function syncSessionStats(forceRefresh=false){
  const host=$('inspectorBody')?.querySelector('[data-session-stats-host]');
  const session=current();
  const usable=tab==='stats'&&host&&session&&!session.demo&&session.id;
  if(!usable){destroySessionStats();return;}
  if(typeof window.BudianSessionStats?.mount!=='function'){
    host.innerHTML='<div class="panel-empty"><strong>'+t('统计组件未加载')+'</strong><span>session-stats.js</span></div>';
    return;
  }
  const id=String(session.id);
  if(!sessionStatsView||sessionStatsSession!==id||sessionStatsView.element.parentNode!==host){
    if(sessionStatsView&&typeof sessionStatsView.destroy==='function')sessionStatsView.destroy();
    sessionStatsView=window.BudianSessionStats.mount(host,id);
    sessionStatsSession=id;
  }else if(forceRefresh){
    sessionStatsView.refresh();
  }
  startSessionStatsPolling();
}
function refreshSessionStats(){
  if(tab==='stats')syncSessionStats(true);
  const id=String(current()?.id||'');
  if(statsFloat&&typeof statsFloat.refresh==='function'&&statsFloatSession===id&&statsFloat.element&&statsFloat.element.isConnected&&document.visibilityState!=='hidden'){
    try{statsFloat.refresh();}catch(e){}
  }
}

// 统计浮窗：不占右栏、不切 tab，点检查器里的「统计」或 /context 即出现。
let statsFloat=null,statsFloatSession=null,statsFloatTimer=null;
function statsFloatVisible(){
  return document.visibilityState!=='hidden'&&Boolean(statsFloat&&statsFloat.element&&statsFloat.element.isConnected);
}
function stopStatsFloatPolling(){
  if(statsFloatTimer){clearInterval(statsFloatTimer);statsFloatTimer=null;}
}
function startStatsFloatPolling(){
  if(statsFloatTimer)return;
  statsFloatTimer=setInterval(()=>{
    if(!statsFloatVisible()){stopStatsFloatPolling();return;}
    if(!statsFloat||typeof statsFloat.refresh!=='function'){stopStatsFloatPolling();return;}
    try{statsFloat.refresh();}catch(e){}
  },3000);
}
function closeStatsFloat(){
  stopStatsFloatPolling();
  if(statsFloat&&typeof statsFloat.destroy==='function')statsFloat.destroy();
  statsFloat=null;statsFloatSession=null;
  document.querySelector('.stats-float-host')?.remove();
}
function openStatsFloat(){
  const session=current();
  if(!session||!session.id||session.demo){toast(t('暂时只能查看真实会话的统计'));return;}
  try{if(typeof closeStatusPreview==='function')closeStatusPreview();}catch(e){}
  const id=String(session.id);
  // 浮窗自身 X 关闭后可能只剩残留引用：先清理，保证首次再点「统计」能重新挂载。
  if(statsFloat&&(!statsFloat.element||!statsFloat.element.isConnected))closeStatsFloat();
  if(statsFloat&&statsFloatSession===id){
    positionStatsFloat();
    startStatsFloatPolling();
    if(typeof statsFloat.refresh==='function'){try{statsFloat.refresh();}catch(e){}}
    return;
  }
  closeStatsFloat();
  if(typeof window.BudianSessionStats?.mount!=='function'){toast(t('统计组件未加载'));return;}
  const host=document.createElement('div');host.className='stats-float-host';
  document.body.appendChild(host);
  try{
    statsFloat=window.BudianSessionStats.mount(host,id,undefined,{variant:'floating'});
  }catch(error){
    statsFloat=null;host.remove();
    toast(t('无法打开统计：{detail}',{detail:String((error&&error.message)||error||'')}));
    return;
  }
  if(!statsFloat||!statsFloat.element||typeof statsFloat.refresh!=='function'){
    statsFloat=null;host.remove();
    toast(t('统计组件未加载'));
    return;
  }
  statsFloatSession=id;
  positionStatsFloat();
  startStatsFloatPolling();
}
function positionStatsFloat(){
  if(!statsFloat||!statsFloat.element)return;
  const card=statsFloat.element;
  if(window.innerWidth<=650){
    card.style.left='8px';card.style.right='8px';card.style.width='auto';
    card.style.top='auto';
    // 浮窗始终停在输入框上方，输入区高度变化时也不遮挡。
    const composer=document.querySelector('.composer');
    const bottom=composer?Math.max(12,window.innerHeight-composer.getBoundingClientRect().top+10):84;
    card.style.bottom=Math.round(bottom)+'px';
    return;
  }
  const inspector=document.querySelector('.inspector');
  const anchor=inspector?.querySelector('[data-do="stats-open"]')||null;
  const rect=anchor?anchor.getBoundingClientRect():null;
  const inspectorClosed=!$('app')||$('app').classList.contains('hide-right');
  const anchorVisible=Boolean(anchor&&rect&&rect.width>0&&rect.height>0&&!inspectorClosed&&getComputedStyle(anchor).visibility!=='hidden');
  const width=Math.min(320,window.innerWidth-16);
  card.style.width=width+'px';
  card.style.left='auto';card.style.bottom='auto';
  if(rect&&anchorVisible){card.style.top=Math.round(rect.bottom+8)+'px';card.style.right=Math.round(Math.max(8,window.innerWidth-rect.right))+'px';}
  else{card.style.top='56px';card.style.right='16px';}
}
window.addEventListener('resize',positionStatsFloat);
// 右栏开合只改变主区宽度，不触发 window.resize：用 ResizeObserver 跟随触发按钮。
if(typeof ResizeObserver==='function'){
  const mainColumn=document.querySelector('.main');
  if(mainColumn)new ResizeObserver(()=>{if(statsFloat&&statsFloat.element)positionStatsFloat();}).observe(mainColumn);
}
window.openStatsFloat=openStatsFloat;
document.addEventListener('pointerdown',event=>{
  if(!statsFloat)return;
  if(event.target.closest('.stats-float-host')||event.target.closest('[data-do="stats-open"]'))return;
  closeStatsFloat();
});
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeStatsFloat();});
// api-bridge 的 /context 回执通过 window 打开统计页并刷新。
window.openInspector=openInspector;
window.refreshSessionStats=refreshSessionStats;
function openInspector(which) { if(which==='stats'){openStatsFloat();return;} tab=which||tab; $('app').classList.remove('hide-right'); renderInspector();updateDrawers(); }
function menu(anchor, html) {
  document.querySelectorAll('.popover-exit').forEach(node=>node.remove());
  const composerHost=anchor.closest('.composer');
  const dialogHost=anchor.closest('dialog');
  const composerMenu=html.includes('class="model-picker')||anchor.id==='permission'||anchor.id==='context';
  const host=dialogHost||document.body;
  host.append($('popover'));
  $('popover').classList.toggle('composer-popover',Boolean(composerHost));
  $('popover').classList.toggle('model-popover',html.includes('class="model-picker'));
  $('popover').classList.toggle('context-popover',anchor.id==='context');
  $('popover').classList.toggle('permission-popover',anchor.id==='permission');
  $('popover').classList.toggle('workspace-popover',anchor.dataset.do==='workspace');
  $('popover').classList.toggle('language-popover',anchor.dataset.do==='language-menu');
  $('popover').classList.toggle('session-popover',anchor.dataset.do==='session-menu');
  // 三角朝向：任何触发器打开菜单时置 aria-expanded，收起时由 closeMenu 复位。
  // 工作区按钮的三角靠这个属性翻转。
  if(anchor.hasAttribute('aria-expanded'))anchor.setAttribute('aria-expanded','true');
  $('popover').innerHTML=html; $('popover').hidden=false;
  const rect=anchor.getBoundingClientRect(), pop=$('popover');
  pop.style.left=''; pop.style.right=''; pop.style.top=''; pop.style.bottom='';
  pop.style.width=''; pop.style.maxHeight=''; pop.style.overflowY=''; pop.style.position='';
  if(composerHost&&composerMenu&&!dialogHost){
    // Composer menus live in the viewport layer (body) so their position is
    // independent of the shell's clip/offset. Align to the trigger: model and
    // context center on it, permission aligns left. Open above the whole
    // composer-inner (status row included) so neither the status capsules nor
    // the prompt are covered, and clamp to the viewport so tall menus scroll
    // internally instead of being cut off.
    const inner=composerHost.closest('.composer-inner')||composerHost;
    const innerRect=inner.getBoundingClientRect();
    const gap=8, viewportTop=8;
    const boundaryTop=innerRect.top-gap;
    const width=pop.offsetWidth;
    const aligned=anchor.id==='permission'?rect.left:rect.left+rect.width/2-width/2;
    pop.style.left=Math.round(Math.max(8,Math.min(aligned,innerWidth-width-8)))+'px';
    const available=Math.max(96,Math.floor(boundaryTop-viewportTop));
    const naturalHeight=Math.max(pop.scrollHeight,pop.offsetHeight);
    pop.style.maxHeight=Math.min(naturalHeight,available)+'px';
    pop.style.overflowY=naturalHeight>available?'auto':'';
    pop.style.top=Math.round(Math.max(viewportTop,boundaryTop-pop.offsetHeight))+'px';
    pop.style.bottom='auto';
  }else if(composerHost){
    pop.style.position='absolute';
    const container=host.getBoundingClientRect();
    const desired=anchor.id==='permission'?rect.left-container.left:anchor.id==='context'?rect.left-container.left+rect.width/2-pop.offsetWidth/2:rect.right-container.left-pop.offsetWidth;
    pop.style.left=Math.max(4,Math.min(desired,container.width-pop.offsetWidth-4))+'px';
    pop.style.top='auto';
    pop.style.bottom=Math.max(4,container.bottom-rect.top+6)+'px';
  }else{
    pop.style.bottom='auto';
    pop.style.left=Math.max(8,Math.min(anchor.dataset.do==='workspace'?rect.left:rect.right-pop.offsetWidth,innerWidth-pop.offsetWidth-8))+'px';
    const above=Math.max(8,Math.min(rect.top-pop.offsetHeight-8,innerHeight-pop.offsetHeight-8));
    if(anchor.dataset.do==='session-menu'){
      const below=rect.bottom+6;
      pop.style.top=(below+pop.offsetHeight<=innerHeight-8?below:above)+'px';
    }else{
      pop.style.top=above+'px';
    }
  }
}
function formatTokenCount(value){
  if(!Number.isFinite(value))return '—';
  if(value>=1e6)return (Math.round(value/1e4)/100)+'M';
  if(value>=1e3)return Math.round(value/1e3)+'K';
  return String(Math.round(value));
}
// 思考 token 用 1.2k 这样的紧凑写法（需求示例），不用 formatTokenCount 的整数 K。
function formatThoughtTokens(value){
  if(!Number.isFinite(value)||value<=0)return '';
  if(value>=1e6)return (Math.round(value/1e5)/10)+'M';
  if(value>=1e3)return (Math.round(value/1e2)/10)+'k';
  return String(Math.round(value));
}
// 思考 token 来源：优先 context.updated.reasoning_tokens；老事件/中断时回退到
// 最后一条带 usage 的助手消息（completion_tokens_details 或顶层字段）。
function sessionReasoningTokens(session){
  if(!session||session.demo)return 0;
  const details=session.contextDetails;
  const fromContext=Number(details&&details.reasoning_tokens);
  if(Number.isFinite(fromContext)&&fromContext>0)return fromContext;
  const messages=Array.isArray(session.messages)?session.messages:[];
  for(let index=messages.length-1;index>=0;index--){
    const message=messages[index];
    const direct=Number(message&&message.reasoning_tokens);
    if(Number.isFinite(direct)&&direct>0)return direct;
    const usage=message&&message.usage;
    if(!usage||typeof usage!=='object')continue;
    const nested=usage.completion_tokens_details;
    const value=Number((nested&&nested.reasoning_tokens)??usage.reasoning_tokens);
    if(Number.isFinite(value)&&value>0)return value;
  }
  return 0;
}
// 上下文弹窗：demo 会话保留演示值；真实会话防御性读 bridge 写入的 session.contextDetails，无数据显示“暂无数据”。
// 上下文百分比：bridge 写入的 percent 是 0–1 的比例（0.4784 表示 47.84%），
// 这里以前直接当 0–100 用，导致环与菜单显示 0.5%、统计浮窗显示 48%——同一屏三个口径。
// 优先用 used/limit 算，比例字段只做兜底。
function contextPercent(details){
  const used=Number(details&&details.used_tokens),limit=Number(details&&details.context_limit);
  if(Number.isFinite(used)&&Number.isFinite(limit)&&limit>0)return Math.max(0,Math.min(100,used/limit*100));
  const ratio=Number(details&&details.percent);
  if(!Number.isFinite(ratio))return NaN;
  return Math.max(0,Math.min(100,ratio<=1?ratio*100:ratio));
}
function contextMetricBox(){
  const session=current();
  if(session?.demo)return '<div class="metric-box"><strong>'+t('上下文详情')+'</strong><dl><dt>'+t('已使用')+'</dt><dd>'+(contextTokens>0?Math.round(contextTokens/1000)+'K / 1M · '+(contextTokens/10000).toFixed(1)+'%':t('暂无数据'))+'</dd></dl>'+(contextTokens>0?'<div class="progress-bar" role="progressbar" aria-label="'+t('上下文已使用')+'" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+(contextTokens/10000)+'"><span style="width:'+contextTokens/10000+'%"></span></div><dl><dt>'+t('平均缓存命中率')+'</dt><dd>98%</dd><dt>'+t('平均生成速度')+'</dt><dd>162 tok/s</dd></dl>':'')+'</div>';
  const raw=session&&!session.demo&&session.contextDetails&&typeof session.contextDetails==='object'?session.contextDetails:null;
  const used=Number(raw?raw.used_tokens:NaN);
  const limit=Number(raw?raw.context_limit:NaN);
  const percent=contextPercent(raw);
  const cache=Number(raw?raw.cache_hit_rate:NaN);
  const speed=Number(raw?raw.tokens_per_second:NaN);
  const cost=Number(raw?raw.cost:NaN);
  // 思考 token：context.updated 优先；缺失时回退到助手消息 usage（中断/旧事件）。
  const reasoning=Number(raw?(raw.reasoning_tokens??sessionReasoningTokens(session)):NaN);
  if(!raw||(!Number.isFinite(used)&&!Number.isFinite(percent)&&!Number.isFinite(cache)&&!Number.isFinite(speed)&&!Number.isFinite(cost)&&!Number.isFinite(reasoning)))
    return '<div class="metric-box"><strong>'+t('上下文详情')+'</strong><p class="quiet">'+t('暂无数据')+'</p></div>';
  let html='<div class="metric-box"><strong>'+t('上下文详情')+'</strong>';
  if(Number.isFinite(used)||Number.isFinite(percent)){
    const width=Number.isFinite(percent)?Math.max(0,Math.min(100,percent)):0;
    html+='<dl><dt>'+t('已使用')+'</dt><dd>'+(Number.isFinite(used)?formatTokenCount(used)+(Number.isFinite(limit)?' / '+formatTokenCount(limit):''):'—')+' · '+(Number.isFinite(percent)?(Math.round(percent*10)/10)+'%':'—')+'</dd></dl>'+
      '<div class="progress-bar" role="progressbar" aria-label="'+t('上下文已使用')+'" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+Math.round(width)+'"><span style="width:'+width+'%"></span></div>';
  }
  html+='<dl>';
  if(Number.isFinite(reasoning)&&reasoning>0)html+='<dt>'+t('思考')+'</dt><dd>'+formatThoughtTokens(reasoning)+' tokens</dd>';
  if(Number.isFinite(cache))html+='<dt>'+t('平均缓存命中率')+'</dt><dd>'+(Math.round(cache*1000)/10)+'%</dd>';
  if(Number.isFinite(speed))html+='<dt>'+t('平均生成速度')+'</dt><dd>'+(Math.round(speed*10)/10)+' tok/s</dd>';
  if(Number.isFinite(cost))html+='<dt>'+t('累计成本')+'</dt><dd>$'+(Math.round(cost*10000)/10000)+'</dd>';
  html+='</dl></div>';
  return html;
}
function openMenu(kind,anchor) {
  if(kind==='permission') menu(anchor,'<div class="permission-menu" role="group" aria-label="'+t('执行权限')+'">'+[['ask','shield',t('自动审批'),t('明显恶意时拦截，其余自动放行')],['full','shieldAlert',t('完全权限'),t('允许代理执行工具并联网，无需逐次确认')]].map(([value,symbol,title,description])=>'<button type="button" aria-label="'+title+t('，')+description+'" class="permission-option '+(value==='full'?'permission-full':'')+'" data-do="permission" data-value="'+value+'" aria-pressed="'+(permission===value)+'">'+icon(symbol)+'<span class="permission-copy"><strong>'+title+'</strong><small>'+description+'</small></span>'+(permission===value?icon('check'):'')+'</button>').join('')+'</div>');
  if(kind==='model') openModelPicker(anchor);
  if(kind==='context') menu(anchor,contextMetricBox());
}
function goalDialog(proposedGoal) {
  if(proposedGoal===undefined){const goal=currentGoalRecord();if(goal&&goal.text)proposedGoal=String(goal.text);}
  if(proposedGoal===undefined)proposedGoal=goalText;
  dialog(t('修改目标'),'<form id="goalForm" class="goal-edit-dialog"><label for="goalText">'+t('调整目标内容')+'</label><textarea id="goalText" name="goal" required rows="8">'+escapeHTML(proposedGoal)+'</textarea><div class="goal-edit-foot"><span>'+t('保存后目标立即生效；暂停只停自动续跑，不影响正在进行的回复。')+'</span><button class="goal-send" type="submit">'+t('保存')+' '+icon('check')+'</button></div></form>',true);
}
const questionItems=[
  {title:t('你希望优先实现哪一部分？'),options:[t('首页与输入区（推荐）'),t('会话与消息'),t('设置与模型')]},
  {title:t('你更喜欢哪种界面密度？'),options:[t('简洁舒展（推荐）'),t('紧凑高效'),t('跟随屏幕调整')]},
  {title:t('工作过程需要展示多少细节？'),options:[t('默认折叠，按需展开（推荐）'),t('始终展示摘要'),t('尽量展示完整过程')]},
  {title:t('完成后希望如何查看结果？'),options:[t('在当前对话查看（推荐）'),t('优先打开文件预览'),t('先展示任务摘要')]}
];
let questionAnswers=[];
function question(){
  const item=questionItems[questionIndex],saved=questionAnswers[questionIndex]||{};
  const customOpen=Boolean(saved.customMode);
  $('interaction').innerHTML='<form id="questionForm" class="interaction question-card"><div class="question-head"><div><span class="question-kicker">'+t('需要你的选择')+'</span><h3>'+escapeHTML(item.title)+'</h3></div><div class="question-nav">'+button('previous-question','‹',undefined,'question-prev')+'<span>'+(questionIndex+1)+' / '+questionItems.length+'</span></div></div><div class="choice-list">'+item.options.map((text,index)=>'<label class="question-choice"><input type="radio" name="answer" value="'+index+'" '+((saved.answer??'0')===String(index)?'checked':'')+'><span class="choice-letter">'+String.fromCharCode(65+index)+'</span><span>'+escapeHTML(text)+'</span></label>').join('')+'</div><div class="question-custom-area '+(customOpen?'is-open':'')+'">'+button('question-custom',(customOpen?icon('send')+t('提交补充'):icon('edit')+t('用户补充')),undefined,'question-custom-toggle')+'<textarea id="customAnswer" name="custom" aria-label="'+t('补充说明')+'" placeholder="'+t('输入你的补充…')+'" '+(customOpen?'':'hidden')+'>'+escapeHTML(saved.custom||'')+'</textarea>'+(customOpen?button('question-custom-save',t('保存'),undefined,'question-custom-save'):'')+'</div><div class="question-actions">'+button('skip-question',t('忽略'),undefined,'question-skip')+'<button class="question-next">'+(questionIndex===questionItems.length-1?t('提交'):t('下一个'))+'</button></div></form>';
  const prev=$('interaction').querySelector('[data-do=previous-question]');prev.disabled=questionIndex===0;
  requestAnimationFrame(positionQuestionOverlay);
}
function positionQuestionOverlay(){const host=$('interaction'),inner=host?.parentElement,composer=$('composer');if(!host?.querySelector('#questionForm')||!inner||!composer)return;const innerRect=inner.getBoundingClientRect(),composerRect=composer.getBoundingClientRect();host.style.setProperty('--question-overlay-width',Math.round(composerRect.width)+'px');host.style.setProperty('--question-overlay-bottom',Math.max(0,Math.round(innerRect.bottom-composerRect.bottom))+'px');}
function saveQuestionAnswer(){const form=$('questionForm');if(!form)return;const data=new FormData(form),custom=String(data.get('custom')||'').trim(),customOpen=!$('customAnswer').hidden;if(customOpen&&custom){questionAnswers[questionIndex]={type:'custom',custom,customMode:true};return;}const previous=questionAnswers[questionIndex]||{};questionAnswers[questionIndex]={...previous,answer:String(data.get('answer')||previous.answer||'0'),custom,customMode:customOpen};}
function advanceQuestion(){questionIndex++;if(questionIndex<questionItems.length)question();else{$('interaction').innerHTML='';questionIndex=0;questionAnswers=[];toast(t('已提交'));}}
function submitCustomAnswer(){const input=$('customAnswer'),custom=String(input?.value||'').trim();if(!custom){input?.focus();return;}questionAnswers[questionIndex]={type:'custom',custom,customMode:true};advanceQuestion();}

function showStartupLoading(onReady) {
  if(typeof closeSettingsPage==='function')closeSettingsPage();
  $('onboarding').hidden=false;
  onboardingStep='loading';
  $('onboardingContent').innerHTML='<div class="startup-loading"><span class="budian startup-mascot" aria-hidden="true"></span><div class="startup-name">BUDIAN HARNESS</div><div class="startup-status" role="status"><span class="spinner" aria-hidden="true"></span><span>loading</span></div></div>';
  // OpenCode: keep the startup loading screen fixed at 1.5s for the launch ritual.
  const firstRun=(()=>{try{return localStorage.getItem('budian-onboarded')!=='true';}catch(e){return true;}})();
  setTimeout(onReady,firstRun?1500:180);
}
function showOnboardingWelcome() {
  onboardingStep='welcome';
  $('onboardingContent').innerHTML='<span class="budian hero-mark"></span><h2 class="typed">Hi! I\'m Budian.</h2><label class="agreement"><input type="checkbox" id="agreement"><span>'+t('我已阅读并同意')+'</span><button type="button" class="agreement-link" data-do="about-agreement">'+t('《用户协议》')+'</button></label>'+button('start',t('开始使用'),undefined,'secondary');
  document.querySelector('[data-do="start"]').disabled=true;
}
function startOnboarding() { showStartupLoading(showOnboardingWelcome); }
function startApplication() {
  let needsOnboarding=true;
  try { needsOnboarding=localStorage.getItem('budian-onboarded')!=='true'; } catch {}
  showStartupLoading(()=>{
    if(needsOnboarding)showOnboardingWelcome();
    else { $('onboarding').hidden=true; onboardingStep=''; if(typeof window.maybeAutoCheckUpdates==='function')setTimeout(()=>window.maybeAutoCheckUpdates(),300); }
  });
}
// 斜杠命令的本地/真实共用：按 id、名称前缀或 1-based 序号解析模型。
function resolveSlashModelArgument(argument){
  const raw=String(argument||'').trim();
  const entries=[];
  providers.forEach((provider,index)=>{
    for(const id of Array.isArray(provider.models)?provider.models:[])entries.push({id:String(id),providerIndex:index});
  });
  if(!entries.length)return null;
  if(/^\d+$/.test(raw))return entries[Number(raw)-1]||null;
  const lowered=raw.toLowerCase();
  let hit=entries.find(item=>item.id.toLowerCase()===lowered);
  if(!hit)hit=entries.find(item=>item.id.toLowerCase().startsWith(lowered));
  return hit||null;
}
// /model 的实际状态同步：providerIndex/model/efforts/effort 一起改，再重绘模型条。
// 后端 run.started 与本地 demo 都走这里，避免下一条消息继续发旧模型。
function effortLevelsFor(config){
  const source=Array.isArray(config?.available_efforts)&&config.available_efforts.length
    ?config.available_efforts
    :(Array.isArray(config?.efforts)?config.efforts:[]);
  return [...new Set(source.map(String).filter(Boolean))];
}
function applyModelSelection(modelId,effortId){
  return applyModelSelectionWithProvider(modelId,effortId,undefined);
}
function reconcilePendingModelSelection(session){
  if(!pendingModelSelection)return;
  const currentId=isHome?'':String(session&&session.id||'');
  if(pendingModelSelection.sessionId){
    if(pendingModelSelection.sessionId!==currentId)pendingModelSelection=null;
  }else if(currentId){
    pendingModelSelection.sessionId=currentId;
  }
}
function noteSlashModelSelection(text){
  const raw=String(text||'');
  if(!raw.startsWith('/model'))return;
  const target=resolveSlashModelArgument(raw.slice(6));
  if(!target){pendingModelSelection=null;return;}
  const session=current();
  pendingModelSelection={
    modelId:String(target.id),
    providerIndex:Number(target.providerIndex),
    sessionId:isHome?'':String(session&&session.id||''),
    command:raw.trim(),
    at:Date.now()
  };
}
function takePendingModelProviderIndex(modelId){
  const pending=pendingModelSelection;
  if(!pending)return undefined;
  const session=current();
  const currentId=isHome?'':String(session&&session.id||'');
  if(pending.sessionId&&pending.sessionId!==currentId){pendingModelSelection=null;return undefined;}
  if(pending.modelId!==modelId)return undefined;
  pendingModelSelection=null;
  return pending.providerIndex;
}
function modelProviderIndexFor(id,preferred,preserveCurrent=false){
  if(preferred!==undefined&&preferred!==null){
    const index=Number(preferred);
    if(Number.isInteger(index)&&index>=0&&index<providers.length
      &&Array.isArray(providers[index].models)&&providers[index].models.includes(id))
      return index;
    return providers.findIndex(provider=>Array.isArray(provider.models)&&provider.models.includes(id));
  }
  if(preserveCurrent){
    const active=providers[providerIndex];
    if(active&&Array.isArray(active.models)&&active.models.includes(id))return providerIndex;
  }
  return providers.findIndex(provider=>Array.isArray(provider.models)&&provider.models.includes(id));
}
function applyModelSelectionWithProvider(modelId,effortId,preferredProviderIndex){
  const id=String(modelId||'').trim();
  if(!id)return false;
  const usePending=preferredProviderIndex===undefined;
  const preferred=usePending?takePendingModelProviderIndex(id):preferredProviderIndex;
  const index=modelProviderIndexFor(id,preferred,usePending&&preferred===undefined);
  if(index>=0)providerIndex=index;
  const changed=String(model)!==id;
  model=id;
  const config=configFor(id);
  const levels=effortLevelsFor(config);
  efforts=levels.length?levels:[...efforts];
  const wanted=String(effortId||'');
  if(wanted&&efforts.includes(wanted))effort=wanted;
  else if(!efforts.includes(effort))effort=efforts.at(-1)||effort;
  renderStrip();
  try{if(typeof window.saveModelPreference==='function')window.saveModelPreference();}catch{}
  try{if(typeof renderSettings==='function'&&!$('settingsPage').hidden)renderSettings();}catch{}
  return changed;
}
window.applyModelSelection=applyModelSelection;
function appendLocalCommandReceipt(text,command){
  if(!current().messages)current().messages=[];
  current().messages.push({role:'user',text:String(text),synthetic:true,commandResult:String(command),ts:Date.now()});
}
function send(queuedText) {
  if(busy&&$('prompt').value.trim()){queue.push($('prompt').value.trim());$('prompt').value='';resizePrompt();renderQueue();updateSendControl();return;}
  if(busy) { stopMockRun();$('interaction').innerHTML='';renderFeed();toast(t('已停止运行，输入框中的草稿已保留'));return; }
  const text=queuedText??$('prompt').value.trim();if(!text)return;
  $('suggestions').hidden=true;
  noteSlashModelSelection(text);
  // 斜杠命令 /model：demo/本地路径直接同步选择器并给出回执；真实会话由
  // bridge 在 run.started 回传最终 model 后调用同一个 applyModelSelection。
  if(text.startsWith('/model')){
    const target=resolveSlashModelArgument(text.slice(6));
    if(current().demo){
      $('prompt').value='';
      resizePrompt();
      if(!target){toast(t('用法：/model <id 或序号>'));return;}
      const previous=model;
      const changed=applyModelSelectionWithProvider(target.id,undefined,target.providerIndex);
      pendingModelSelection=null;
      appendLocalCommandReceipt(changed?t('模型已切换：{from} → {to}。',{from:previous,to:target.id}):t('当前会话模型已经是 {model}，无需切换。',{model:target.id}),'model');
      renderFeed();
      return;
    }
  }
  // /context：先打开统计 tab，回执到达后再刷新一次；demo 没有接口时显示空态。
  if(text.startsWith('/context')){
    openInspector('stats');
    if(current().demo){
      $('prompt').value='';
      resizePrompt();
      appendLocalCommandReceipt(t('暂时只能查看真实会话的统计'),'context');
      renderFeed();
      return;
    }
  }
  if(text.startsWith('/goal')) { const proposed=text.slice(5).trim();$('prompt').value='';resizePrompt();if(proposed)goalDialog(proposed);else openInspector('goal');return; }
  if(text.startsWith('/plan')) {
    if(isHome){newSession(true);isHome=false;}
    current().hasPlan=true;
    files['plan.md'].lines.push('',text.slice(5).trim()||'补充实施计划');
    selectedFile='plan.md';
    if(!openFiles.includes('plan.md'))openFiles.push('plan.md');
    renderFeed();
    $('interaction').innerHTML='<div class="interaction"><h3><button type="button" class="inline-file" data-do="file" data-value="plan.md">plan.md</button></h3><p>'+t('计划已写入，等待批准。')+'</p><div class="actions">'+button('revise-plan',t('修改计划'),undefined,'secondary')+button('approve-plan',t('批准并执行'),undefined,'primary')+'</div></div>';
    $('prompt').value='';
    resizePrompt();
    return;
  }
  if(text.startsWith('/压缩')||text.startsWith('/compact')) { $('prompt').value='';resizePrompt();compressContext();return; }
  if(isHome) newSession(true);
  if(current().name===t('新建对话'))current().name=text.slice(0,18);
  current().messages.push({role:'user',text:text+(refs.length?'\n'+refs.map(r=>'@'+r).join(' '):''),ts:Date.now()});refs=[];$('references').hidden=true;
  isHome=false;notifyActiveSession();busy=true;startRunClock();if(queuedText===undefined){$('prompt').value='';resizePrompt();}renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
  const session=current();
  pendingRun=()=>runMockToolSequence(session,text);
  if(permission==='ask')document.dispatchEvent(new CustomEvent('approval-demo'));
  else {const start=pendingRun;pendingRun=null;start();}
}
function zdCopyText(text){
  const value=String(text??'');
  return new Promise(resolve=>{
    const fallback=()=>{
      let copied=false;
      try{
        const area=document.createElement('textarea');
        area.value=value;area.setAttribute('readonly','');
        area.style.position='fixed';area.style.left='-9999px';area.style.top='0';area.style.opacity='0';
        document.body.appendChild(area);area.focus();area.select();
        copied=document.execCommand('copy');
        area.remove();
      }catch(_){copied=false;}
      resolve(Boolean(copied));
    };
    if(navigator.clipboard&&typeof navigator.clipboard.writeText==='function'){
      navigator.clipboard.writeText(value).then(()=>resolve(true),fallback);
    }else fallback();
  });
}
window.zdCopyText=zdCopyText;
let imageLightboxState={lastFocus:null,onKey:null};
function zdImageUrl(source){
  const value=String(source||'').trim();
  if(!value)return '';
  if(/^https?:\/\//i.test(value)||/^\/api\/files(?:\?|$)/.test(value)||/^blob:/i.test(value)||/^data:image\//i.test(value))return value;
  return '/api/files?path='+encodeURIComponent(value);
}
function zdImageName(source,provided){
  if(provided&&String(provided).trim())return String(provided).trim();
  const clean=String(source||'').split(/[?#]/)[0];
  const part=clean.split(/[\\/]/).pop()||'';
  try{return decodeURIComponent(part);}catch(_){return part;}
}
function closeImageLightbox(){
  const overlay=document.getElementById('imageLightbox');
  if(!overlay)return;
  overlay.hidden=true;
  document.body.classList.remove('image-lightbox-open');
  if(imageLightboxState.onKey)document.removeEventListener('keydown',imageLightboxState.onKey,true);
  imageLightboxState.onKey=null;
  const last=imageLightboxState.lastFocus;
  imageLightboxState.lastFocus=null;
  if(last&&last.isConnected&&typeof last.focus==='function')last.focus({preventScroll:true});
}
function ensureImageLightbox(){
  let overlay=document.getElementById('imageLightbox');
  if(overlay)return overlay;
  overlay=document.createElement('div');
  overlay.id='imageLightbox';
  overlay.className='image-lightbox';
  overlay.hidden=true;
  overlay.setAttribute('role','dialog');
  overlay.setAttribute('aria-modal','true');
  overlay.setAttribute('aria-labelledby','imageLightboxName');
  overlay.innerHTML='<div class="image-lightbox-panel">'+
    '<button type="button" class="image-lightbox-close" aria-label="'+escapeHTML(t('关闭图片预览'))+'"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>'+
    '<img alt="" decoding="async">'+
    '<div class="image-lightbox-caption" id="imageLightboxName"></div>'+
    '<div class="image-lightbox-error" role="status" hidden>'+escapeHTML(t('图片加载失败'))+'</div>'+
    '</div>';
  document.body.appendChild(overlay);
  overlay.addEventListener('click',event=>{
    if(event.target===overlay||event.target.closest('.image-lightbox-close'))closeImageLightbox();
  });
  const img=overlay.querySelector('img'),error=overlay.querySelector('.image-lightbox-error');
  img.addEventListener('load',()=>{img.hidden=false;if(error)error.hidden=true;});
  img.addEventListener('error',()=>{img.hidden=true;if(error)error.hidden=false;});
  return overlay;
}
window.zdOpenImage=function(source,name){
  const url=zdImageUrl(source);
  if(!url)return false;
  const overlay=ensureImageLightbox();
  if(overlay.hidden)imageLightboxState.lastFocus=document.activeElement;
  const img=overlay.querySelector('img'),error=overlay.querySelector('.image-lightbox-error');
  const caption=overlay.querySelector('.image-lightbox-caption');
  const label=zdImageName(source,name)||t('图片');
  img.hidden=true;img.alt=label;
  if(error)error.hidden=true;
  if(caption)caption.textContent=label;
  img.src=url;
  overlay.hidden=false;
  document.body.classList.add('image-lightbox-open');
  if(!imageLightboxState.onKey){
    imageLightboxState.onKey=event=>{
      if(event.key==='Escape'){event.preventDefault();closeImageLightbox();return;}
      if(event.key==='Tab'){
        const focusable=[...overlay.querySelectorAll('button,[href],input,select,textarea,[tabindex]:not([tabindex="-1"])')]
          .filter(node=>!node.hidden&&!node.disabled&&node.getClientRects().length);
        if(!focusable.length){event.preventDefault();return;}
        const first=focusable[0],last=focusable.at(-1),active=document.activeElement;
        if(event.shiftKey&&(active===first||!overlay.contains(active))){event.preventDefault();last.focus();}
        else if(!event.shiftKey&&(active===last||!overlay.contains(active))){event.preventDefault();first.focus();}
      }
    };
    document.addEventListener('keydown',imageLightboxState.onKey,true);
  }
  requestAnimationFrame(()=>{const close=overlay.querySelector('.image-lightbox-close');if(close)close.focus({preventScroll:true});});
  return true;
};
function copyTurnText(role,turnIndex){
  const turn=turnList().find(item=>item.userIndex===Number(turnIndex));
  if(!turn)return '';
  if(role==='user')return String(turn.user&&turn.user.text||'');
  return turn.assistants.map(entry=>String(entry.message&&entry.message.text||'')).filter(Boolean).join('\n\n');
}
function setCopyActionState(button,ok){
  if(!button)return;
  const label=ok?t('已复制'):t('复制失败');
  const original=button.dataset.copyLabel||t('复制');
  button.classList.toggle('is-copied',ok);
  button.setAttribute('aria-label',label);button.title=label;
  button.innerHTML=icon(ok?'check':'copy')+'<span class="sr-only">'+escapeHTML(label)+'</span>';
  const feedback=button.parentElement&&button.parentElement.querySelector('.zd-action-feedback');
  if(feedback)feedback.textContent=label;
  clearTimeout(button.__zdCopyTimer);
  button.__zdCopyTimer=setTimeout(()=>{
    button.classList.remove('is-copied');
    button.setAttribute('aria-label',original);button.title=original;
    button.innerHTML=icon('copy')+'<span class="sr-only">'+escapeHTML(original)+'</span>';
    if(feedback)feedback.textContent='';
  },1500);
}
document.addEventListener('click',event=>{
  try{
    const target=event.target&&event.target.closest&&event.target.closest('[data-do="user-image"],.answer-image,.answer-image-button');
    if(!target)return;
    const holder=target.closest('[data-do="user-image"]')||target.closest('.answer-image-button')||target;
    const img=holder.querySelector?holder.querySelector('img'):null;
    const source=(holder.dataset&&holder.dataset.value)||(img&&(img.currentSrc||img.src))||(holder.dataset&&holder.dataset.zdImage)||(holder.getAttribute&&holder.getAttribute('src'))||'';
    if(!source)return;
    event.preventDefault();event.stopPropagation();
    if(typeof event.stopImmediatePropagation==='function')event.stopImmediatePropagation();
    window.zdOpenImage(source,(holder.dataset&&holder.dataset.imageName)||(img&&img.alt)||'');
  }catch(_){}
},true);
document.addEventListener('click', event=>{
  const traceSummary=event.target&&event.target.closest&&event.target.closest('.run-trace > .run-trace-heading');
  if(traceSummary){
    const trace=traceSummary.parentElement;
    if(trace&&trace.dataset.traceKey){
      // 录制用户显式选择；原生 details 随后自行开合，后续渲染以这份选择为准。
      traceOpenChoice.set(trace.dataset.traceKey,{open:!trace.open,runId:trace.dataset.runId||''});
    }
  }
  const el=event.target.closest('[data-do]');
  if(!event.target.closest('.composer-status'))closeStatusPreview();
  if(!event.target.closest('#suggestions')&&!event.target.closest('[data-do=attach]')&&!event.target.closest('#prompt')){$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');}
  if(!el) { if(!event.target.closest('#popover'))closeMenu();return; }
  const action=el.dataset.do,value=el.dataset.value;
  if(action!=='status-preview'&&el.closest('#contextStrip')&&statusPreviewOpen)renderStatusPreview(statusPreviewForChip(el));
  if(action==='file'&&el.closest('.tool-detail summary'))event.preventDefault();
  if((action==='picker-model'||action==='picker-provider')&&pendingModelSelection)pendingModelSelection=null;
  if(typeof handleModelPickerAction==='function'&&handleModelPickerAction(action,value,el))return;
  if(typeof handleSettingsPageAction==='function'&&handleSettingsPageAction(action,value,el))return;
  if(action==='remote'){if(typeof window.openRemoteShareDialog==='function')window.openRemoteShareDialog();return;}
  if(action!=='menu'&&action!=='session-menu') closeMenu();
  switch(action) {
    case 'revise-plan': $('prompt').value='/plan ';resizePrompt();$('prompt').focus();break;
    case 'approve-plan':$('interaction').innerHTML='';$('prompt').value=t('按 plan.md 执行');resizePrompt();send();break;
    case 'setup-provider': showApiSetup();break;
    case 'provider-menu': menu(el,providers.map((provider,index)=>provider.disabled?'':button('pick-provider',escapeHTML(provider.name),index)).join(''));break;
    case 'pick-provider': pendingModelSelection=null;providerIndex=Number(value);openMenu('model',$('modelControl'));break;
    case 'jump': if(matchMedia('(hover: none)').matches&&!el.classList.contains('preview-open')){document.querySelectorAll('.jump-mark.preview-open').forEach(mark=>{mark.classList.remove('preview-open');mark.setAttribute('aria-expanded','false');});el.classList.add('preview-open');el.setAttribute('aria-expanded','true');}else{el.classList.remove('preview-open');el.setAttribute('aria-expanded','false');$(value)?.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});}break;
    case 'toggle-cot': {
      const open=[...document.querySelectorAll('[data-reasoning-step]')].some(node=>node.dataset.reasoningStep===value);
      cotOpenChoice.set(value,!open);
      renderFeed();
      break;
    }
    case 'toggle-turn-process': {
      const turnNode=el.closest('.assistant-turn');
      if(!turnNode)break;
      const key=String(value||''),runId=String(el.dataset.runId||'');
      const open=turnNode.dataset.turnProcess!=='expanded';
      turnFoldOpenChoice.set(key,{open,runId});
      turnNode.dataset.turnProcess=open?'expanded':'collapsed';
      el.setAttribute('aria-expanded',open?'true':'false');
      el.setAttribute('aria-label',t(open?'收起本轮过程':'展开本轮过程'));
      const action=el.querySelector('.turn-fold-action');
      if(action)action.textContent=t(open?'收起':'展开');
      break;
    }
    case 'background-shell': backgroundShell(value);break;
    case 'deliverable-open': deliverableFileAction(value,'open');break;
    case 'deliverable-reveal': deliverableFileAction(value,'reveal');break;
    case 'skip-question': questionAnswers[questionIndex]={skipped:true};advanceQuestion();break;
    case 'previous-question': saveQuestionAnswer();questionIndex=Math.max(0,questionIndex-1);question();break;
    case 'question-custom': {
      if(!$('customAnswer').hidden){submitCustomAnswer();break;}
      saveQuestionAnswer();questionAnswers[questionIndex]={...(questionAnswers[questionIndex]||{}),customMode:true};question();requestAnimationFrame(()=>$('customAnswer')?.focus());break;
    }
    case 'question-custom-save': submitCustomAnswer();break;
    case 'edit-queue': {
      if($('prompt').value.trim()){toast(t('请先处理输入框中的草稿'));break;}
      const editIndex=Number(value);
      if(pendingModelSelection&&String(queue[editIndex]||'').trim()===pendingModelSelection.command)pendingModelSelection=null;
      $('prompt').value=queue.splice(Number(value),1)[0];resizePrompt();renderQueue();updateSendControl();$('prompt').focus();break;
    }
    case 'queue-send': {
      const index=Number(value);
      if(!Number.isInteger(index)||index<0||index>=queue.length)break;
      const text=queue.splice(index,1)[0];
      renderQueue();
      if(!text)break;
      if(busy){
        stopMockRun();
        $('interaction').innerHTML='';
        renderFeed();
      }
      noteSlashModelSelection(text);
      send(text);
      break;
    }
    case 'remove-queue': {
      const text=queue.splice(Number(value),1)[0];
      if(pendingModelSelection&&String(text||'').trim()===pendingModelSelection.command)pendingModelSelection=null;
      renderQueue();break;
    }
    case 'home': switchReferenceDraft('home');isHome=true;notifyActiveSession();$('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');renderFeed();updateDrawers();break;
    case 'new': {
      if(busy){toast(t('请先停止当前运行，再新建会话'));break;}
      switchReferenceDraft('home');isHome=true;notifyActiveSession();refs=[];queue=[];renderReferences();renderQueue();$('interaction').innerHTML='';$('prompt').value='';resizePrompt();$('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');renderFeed();updateDrawers();$('prompt').focus();break;
    }
    // 运行中禁止切到「别的」会话，但必须允许切回正在运行的那个 —— 否则从首页
    // （home 不拦）出去以后就回不来了，只能按发送键把运行取消掉。
    case 'session': if(busy&&value!==active){toast(t('请先停止当前运行，再切换会话'));break;}switchReferenceDraft(value);active=value;isHome=false;notifyActiveSession();$('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');renderFeed();updateDrawers();break;
    case 'sidebar': $('app').classList.toggle('hide-left');updateDrawers();break;
        case 'close-inspector': $('app').classList.add('hide-right');stopSessionStatsPolling();syncAgentOverviewPolling();syncAgentThreadPolling();updateDrawers();break;
    case 'close-drawers': $('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');stopSessionStatsPolling();syncAgentOverviewPolling();syncAgentThreadPolling();updateDrawers();break;
    case 'status-preview': statusPreviewOpen=event.pointerType==='touch'?!statusPreviewPointerDownOpen:true;renderStatusPreview('task');el.setAttribute('aria-expanded',String(statusPreviewOpen));break;
    case 'status-open': closeStatusPreview();openInspector(value||tab);break;
    case 'inspector': openInspector(value||tab);break;
    case 'copy-user':
    case 'copy-answer': {
      const role=action==='copy-user'?'user':'assistant';
      const turnIndex=el?.dataset.copyTurn??value;
      const text=copyTurnText(role,turnIndex);
      if(!text){if(el)setCopyActionState(el,false);toast(t('复制失败'));break;}
      zdCopyText(text).then(ok=>{
        if(el)setCopyActionState(el,ok);
        if(!ok)toast(t('复制失败'));
      });
      break;
    }
    case 'copy-code': {
      const wrap=el.closest('.md-code-wrap'), pre=wrap&&wrap.querySelector('pre'), label=wrap&&wrap.querySelector('.md-code-copy');
      if(!pre||!label)break;
      const code=pre.textContent||'';
      const done=()=>{label.textContent=t('已复制');label.classList.add('done');setTimeout(()=>{label.textContent=t('复制');label.classList.remove('done');},1200);};
      const fail=()=>{label.textContent=t('复制失败');setTimeout(()=>{label.textContent=t('复制');},1200);};
      zdCopyText(code).then(ok=>ok?done():fail());
      break;
    }
    case 'inspector-tab': if(value==='stats'){openStatsFloat();break;} tab=value;renderInspector();break;
    case 'stats-open': openStatsFloat();break;
    case 'schedules': if(typeof window.openSchedulePanel==='function')window.openSchedulePanel(el);break;
    case 'file': if(files[value]||isImageFilePath(value))openSideDiff(value);else openTextPreview(value);break;
    case 'open-side-diff': openSideDiff(value);break;
    case 'open-trace-diff': {
      const stepId=String(value||'');
      let found=null;
      for(const message of current()?.messages||[]){
        for(const item of Array.isArray(message.tools)?message.tools:[]){
          if(item&&item.id===stepId){found=item;break;}
        }
        if(found)break;
      }
      if(found&&found.diff){
        const path=String(found.file||found.diff.path);
        openSideDiff(path,{file:path,diff:resolveStepDiff(found)||found.diff});
      }
      else openSideDiff(stepId);
      break;
    }
    case 'select-file': { selectedFile=value; selectedTraceDiff=null; const display=String(value).split('/').filter(Boolean).pop(); const match=collectPreviewFiles(new Set()).find(p=>String(p).split('/').filter(Boolean).pop()===display); if(match){openTextPreview(display,match);}else{textPreview=null;renderInspector();} break; }
    case 'close-file': {
      openFiles=openFiles.filter(f=>f!==value);
      if(!openFiles.length&&current()?.demo&&files['App.py'])openFiles=['App.py'];
      selectedFile=openFiles.at(-1)||null;
      textPreview=null;
      if(selectedTraceDiff){
        const baseName=p=>String(p||'').split(/[\\/]/).filter(Boolean).pop()||'';
        const traceName=baseName(selectedTraceDiff.file||selectedTraceDiff.diff?.path);
        if(!selectedFile||traceName===baseName(value)||traceName!==baseName(selectedFile))selectedTraceDiff=null;
      }
      renderInspector();
      break;
    }
    case 'agent': selectedAgent=value;if(selectedAgentRecord())openInspector('agent');break;
    case 'kill-agent': {
      const agent=selectedAgentRecord();
      if(!agent)break;
      if(current().demo){agent.status='stopped';renderFeed();$('app').classList.add('hide-right');updateDrawers();toast(t('子代理已停止 · 主代理已收到通知'));break;}
      const sid=bridgeGoalSid(),agentId=agent.id||agent.agent_id;
      if(!sid||!agentId){toast(t('当前会话未连接后端'));break;}
      (async()=>{
        try{
          const headers={};
          const res=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/agents/'+encodeURIComponent(agentId)+'/kill',{method:'POST',headers});
          const payload=await res.json().catch(()=>({}));
          if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
          toast(t('子代理已停止'));
          // 立刻失效本地线程缓存，面板重拉真实事件（run.cancelled / agent.killed）。
          agentThreads.delete(String(agentId));
          if(selectedAgent===String(agentId)&&tab==='agent')renderInspector();
        }catch(error){toast(t('停止失败：{message}',{message:error.message}));}
      })();
      break;
    }
    case 'menu': openMenu(value,el);break;
    case 'permission': permission=value;renderStrip();if(value==='ask')document.querySelector('[data-do="approval"]')?.click();toast(value==='full'?t('已切换为完全权限'):t('已切换为自动审批'));break;
    case 'model': { pendingModelSelection=null;const [p,m]=value.split('|');model=m;providerIndex=Math.max(0,providers.findIndex(v=>v.name===p));const levels=effortLevelsFor(configFor(m));if(levels.length)efforts=levels;if(!efforts.includes(effort))effort=efforts.at(-1);renderStrip();try{if(typeof window.saveModelPreference==='function')window.saveModelPreference();}catch{}break; }
    case 'effort': effort=value;renderStrip();try{if(typeof window.saveModelPreference==='function')window.saveModelPreference();}catch{}break;
    case 'compress': compressContext();break;
    case 'goal': openInspector('goal');break;
    case 'edit-goal': goalDialog();$('goalForm')?.elements.goal.focus();break;
    case 'memory-refresh': ensureSessionMemory(sessionMemorySid(),true);break;
    case 'memory-save-directives': saveSessionMemory('directives',false);break;
    case 'memory-clear-directives': saveSessionMemory('directives',true);break;
    case 'memory-save-experience': saveSessionMemory('experience',false);break;
    case 'memory-clear-experience': saveSessionMemory('experience',true);break;
    case 'pause-goal': {
      if(bridgeGoalSid()){
        const goal=currentGoalRecord(),action=goal&&goal.status==='paused'?'resume':'pause';
        postGoalAction(action).then(payload=>{if(payload&&action==='pause'&&payload.active_run_id)toast(t('目标已暂停，运行仍在进行'));});
        break;
      }
      goalPaused=!goalPaused;renderStrip();renderInspector();break;
    }
    case 'stop-goal': {
      if(bridgeGoalSid()){postGoalAction('delete');break;}
      goalActive=false;goalPaused=false;renderStrip();renderInspector();break;
    }
    case 'attach': {const panel=$('suggestions');if(!panel.hidden&&panel.dataset.mode==='plus'){panel.hidden=true;el.setAttribute('aria-expanded','false');}else{panel.dataset.mode='plus';renderReferenceSuggestions('',false);panel.hidden=false;el.setAttribute('aria-expanded','true');}break;}
    case 'attach-local': $('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('attachment').click();break;
    case 'quote': refs.push(value);renderReferences();$('prompt').focus();break;
    case 'remove-ref': { const removed=refs.splice(Number(value),1)[0]; disposeReference(removed);renderReferences();break; }
    case 'retry-ref': { const item=refs[Number(value)];if(item&&typeof item.retry==='function')item.retry();else renderReferences();break; }
    case 'workspace': {
      const rows=workspaceNames.map(name=>'<button type="button" class="workspace-option" data-do="pick-workspace" data-value="'+escapeHTML(name)+'" title="'+escapeHTML(name)+'">'+icon('folder')+'<span>'+escapeHTML(workspaceLabel(name))+'</span>'+(name===homeWorkspace?icon('check'):'')+'</button>').join('');
      menu(el,'<div class="workspace-menu"><div class="workspace-menu-title">'+t('工作区')+'</div>'+rows+button('choose-folder',icon('plus')+'<span>'+t('添加工作区')+'</span>',undefined,'workspace-add')+button('create-folder',icon('folder')+'<span>'+t('新建文件夹')+'</span>',undefined,'workspace-add')+'</div>');break;
    }
    case 'pick-workspace': homeWorkspace=value;window.budianWorkspacePath=String(value).startsWith('/')?value:'';textPreview=null;notifyActiveSession();renderStrip();renderSessions();if(tab==='files')renderInspector();break;
    case 'choose-folder': chooseWorkspaceFolder();break;
    case 'create-folder': dialog(t('新建工作区文件夹'),'<form id="workspaceCreateForm" class="dialog-content"><label class="field">'+t('目录绝对路径')+'<input name="path" required placeholder="/root/workspace/new-project" value=""></label><p class="quiet" style="margin:6px 2px 10px">'+t('目录不存在时会自动创建（含父目录）；已存在则直接使用。')+'</p><div class="actions">'+button('close-dialog',t('取消'),undefined,'secondary')+'<button class="primary">'+t('创建并使用')+'</button></div></form>');$('workspaceCreateForm')?.elements.path.focus();break;
    case 'session-menu': menu(el,'<div class="popup-title">'+t('会话操作')+'</div>'+button('rename-session',t('重命名'),value)+button('pin-session',t('置顶 / 取消置顶'),value)+button('archive-session',t('归档'),value));break;
    case 'rename-session': dialog(t('重命名会话'),'<form id="renameForm" class="dialog-content" data-id="'+escapeHTML(value)+'"><label class="field">'+t('会话名称')+'<input name="name" required value="'+escapeHTML(sessions.find(s=>s.id===value).name)+'"></label><div class="actions"><button class="primary">'+t('保存')+'</button></div></form>');break;
    case 'pin-session': {const target=sessions.find(s=>s.id===value);target.pin=!target.pin;renderSessions();if(!current()?.demo)patchSession(value,{pinned:Boolean(target.pin)});break;}
    case 'archive-session': {const target=sessions.find(s=>s.id===value);target.archived=true;if(value===active){isHome=true;notifyActiveSession();renderFeed();}renderSessions();if(!current()?.demo)patchSession(value,{archived:true});toast(t('会话已归档'));break;}
    case 'settings': renderSettings();break;
    case 'settings-tab': settingsTab=value;renderSettings();break;
    case 'provider': providerIndex=Number(value);renderSettings();break;
    case 'add-provider': openProviderPresetMenu(el);break;
    case 'provider-options': menu(el,button('toggle-provider',providers[providerIndex].disabled?t('开启'):providerDisableLabel(),undefined)+button('delete-provider',t('删除'),undefined));break;
    case 'toggle-provider': providers[providerIndex].disabled=!providers[providerIndex].disabled;renderSettings();break;
    case 'delete-provider': if(providers.length===1){providers[0].disabled=true;}else{providers.splice(providerIndex,1);providerIndex=0;}renderSettings();break;
    case 'add-model': modelDialog(-1);break;
    case 'edit-model': modelDialog(Number(value));break;
    case 'delete-model': providers[providerIndex].models.splice(Number(value),1);renderSettings();break;
    case 'show-key': { const input=el.previousElementSibling;input.type=input.type==='password'?'text':'password';break; }
    case 'add-effort': { const name=$('newEffort').value.trim();if(name&&!efforts.includes(name)){efforts.push(name);$('efforts').insertAdjacentHTML('beforeend','<span class="effort" draggable="true" data-effort="'+escapeHTML(name)+'">'+escapeHTML(name)+button('delete-effort','×',name,'')+'</span>');$('newEffort').value='';}break; }
    case 'delete-effort': if(efforts.length>1){efforts=efforts.filter(e=>e!==value);el.parentElement.remove();}break;
    case 'close-dialog': closeDialog();break;
    case 'question': questionIndex=0;questionAnswers=[];question();break;
    case 'approval': $('interaction').innerHTML='<div class="interaction"><h3>'+t('允许执行 Shell？')+'</h3><p>'+t('python3 check_layout.py · 检查工作区布局')+'</p><div class="actions">'+button('reject-tool',t('拒绝'),undefined,'secondary')+button('approve-tool',t('允许本次'),undefined,'primary')+'</div></div>';break;
    case 'approve-tool': $('interaction').innerHTML='';if(pendingRun){const finish=pendingRun;pendingRun=null;finish();}toast(t('工具已获准'));break;
    case 'reject-tool': $('interaction').innerHTML='';stopMockRun();renderFeed();toast(t('工具请求已拒绝'));break;
    case 'answer': {const answer=document.querySelector('input[name="answer"]:checked');if(answer?.value==='1')document.documentElement.dataset.theme='dark';$('interaction').innerHTML='';toast(t('已提交选择，代理继续工作'));break;}
    case 'quick-command': {const command=quickCommandById(value);if(command)insertQuickCommand(command);break;}
    case 'slash': {const text=$('prompt').value;const remainder=text.startsWith('/')?text.replace(/^\/[^\s]*(?:\s+|$)/,''):text;$('prompt').value=value+' '+remainder;resizePrompt();$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('prompt').focus();if(value==='/goal')goalDialog();break;}
    case 'reference': refs.push(value);renderReferences();if($('suggestions').dataset.mode==='mention'){$('prompt').value=$('prompt').value.replace(/@[^\s]*$/,'');resizePrompt();}$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('prompt').focus();break;
    case 'onboarding': closeDialog();startOnboarding();break;
    case 'start': if(!$('agreement').checked)return;onboardingStep='provider';showApiSetup();break;
  }
});
document.addEventListener('toggle',event=>{
  const details=event.target;
  if(!(details instanceof HTMLDetailsElement)||!details.matches('.run-tool'))return;
  const stepId=details.dataset.stepId;
  for(const message of current().messages||[]){
    if(!Array.isArray(message.tools))continue;
    const step=message.tools.find(item=>item.id===stepId);
    if(step){step.open=details.open;break;}
  }
},true);
function workspaceLabel(name){
  const raw=String(name||'');
  if(raw.startsWith('/')){const base=raw.split('/').filter(Boolean).pop();return base||raw;}
  return raw;
}
function openWorkspaceDialog(){
  // 只有绝对路径才适合预填；「不点 AI」这类工作区别名不是路径，留空让用户输入。
  const current=String(homeWorkspace||'').trim();
  const currentPath=current.startsWith('/')?current:'';
  dialog(t('添加工作区'),'<form id="workspacePathForm" class="dialog-content"><label class="field">'+t('工作区绝对路径')+'<input id="workspacePath" name="path" type="text" required placeholder="/Users/you/project" value="'+escapeHTML(currentPath)+'" autocomplete="off" spellcheck="false"></label><p class="quiet">'+t('会话将在该目录下运行；路径需已存在。')+'</p><div class="actions"><button class="primary" type="submit">'+t('使用此工作区')+'</button></div></form>');
  setTimeout(()=>{const field=$('workspacePath');if(field){field.focus();field.select();}},30);
}
function addWorkspaceName(name) {
  if(!name)return;
  if(!workspaceNames.includes(name))workspaceNames.push(name);
  homeWorkspace=name;
  textPreview=null;
  notifyActiveSession();
  try{localStorage.setItem('budian-workspaces',JSON.stringify(workspaceNames));}catch{}
  renderFeed();toast(t('工作区已添加'));
}
// 规整工作区路径：去空白；去掉末尾斜杠（根目录 '/'、'\\' 与 Windows 盘符根 'C:\\' 保留）。
// 系统文件夹选择器返回的是 OS 路径（macOS/Linux 以 '/' 开头，Windows 可能是 'C:\\...'），
// 这里不做 startsWith('/') 限制；该限制只用于浏览器手动输入框的回退校验。
function normalizeWorkspacePath(raw){
  let path=String(raw==null?'':raw).trim();
  if(!path)return '';
  if(path==='/'||path==='\\')return path;
  if(/^[A-Za-z]:[\\/]$/.test(path))return path;
  path=path.replace(/[\\/]+$/,'');
  return path||'/';
}
// 切换工作区的共享落地逻辑：手动输入的绝对路径与桌面端原生选择器共用一套效果。
function applyWorkspacePath(raw){
  const path=normalizeWorkspacePath(raw);
  if(!path)return '';
  if(!workspaceNames.includes(path))workspaceNames.push(path);
  homeWorkspace=path;
  window.budianWorkspacePath=path;
  textPreview=null;
  notifyActiveSession();
  try{localStorage.setItem('budian-workspaces',JSON.stringify(workspaceNames));}catch{}
  // 同一工作区列表由后端共享给局域网设备；这里只记忆已存在的目录，失败不影响本地切换。
  fetch('/api/workspaces',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path,create:false})}).catch(()=>{});
  closeDialog();renderStrip();renderSessions();renderFeed();toast(t('工作区已切换'));
  return path;
}
// 桌面壳（Tauri）桥：与 dist/xiaolan.js、dist/external-links.js 使用同一探测方式。
function tauriInvoke(){
  try{
    const internals=window.__TAURI_INTERNALS__;
    if(internals&&typeof internals.invoke==='function')return (cmd,args)=>internals.invoke(cmd,args);
    const legacy=window.__TAURI__&&window.__TAURI__.core;
    if(legacy&&typeof legacy.invoke==='function')return (cmd,args)=>legacy.invoke(cmd,args);
  }catch(_){}
  return null;
}
async function chooseWorkspaceFolder() {
  const invoke=tauriInvoke();
  if(!invoke){
    // 浏览器只能拿到目录名，拿不到绝对路径；改为显式路径输入，交给后端校验。
    openWorkspaceDialog();
    return;
  }
  try{
    const picked=await invoke('pick_folder');
    if(picked===null||picked===undefined||picked==='')return; // 用户取消选择：静默返回
    applyWorkspacePath(picked);
  }catch(_){
    // 旧版桌面壳没有该命令等情况：提示并回退到手动输入，不让「添加工作区」无响应。
    toast(t('无法打开文件夹选择器，请手动输入路径'));
    openWorkspaceDialog();
  }
}
function referenceName(ref) {
  if(typeof ref==='string')return ref;
  return String((ref&&(ref.name||ref.path))||'');
}
function disposeReference(ref) {
  if(!ref||typeof ref!=='object'||!ref.objectUrl)return;
  try{URL.revokeObjectURL(ref.objectUrl);}catch(_){}
  ref.objectUrl=null;
}
function referenceState(ref) {
  if(ref.error||ref.state==='error')return 'error';
  if(ref.path||ref.state==='ready')return 'ready';
  return 'uploading';
}
function referenceRemoveButton(index,name) {
  const label=t('移除 {name}',{name});
  return '<button type="button" class="ref-remove" data-do="remove-ref" data-value="'+index+'" aria-label="'+escapeHTML(label)+'" title="'+escapeHTML(label)+'">'+icon('x')+'</button>';
}
function renderReferences() {
  const box=$('references');
  box.hidden=!refs.length;
  updateSendControl();
  box.innerHTML=refs.map((ref,index)=>{
    const name=referenceName(ref)||t('未命名');
    if(!ref||typeof ref!=='object'||!ref.attachment){
      return '<span class="ref-chip" title="'+escapeHTML(name)+'"><span class="ref-chip-icon">'+icon('file')+'</span><span class="ref-chip-name">'+escapeHTML(name)+'</span>'+referenceRemoveButton(index,name)+'</span>';
    }
    const state=referenceState(ref);
    const status=state==='error'?t('上传失败'):state==='uploading'?t('上传中'):'';
    const title=name+(status?' · '+status:'');
    const remove=referenceRemoveButton(index,name);
    if(!ref.image){
      const retry=state==='error'
        ?'<button type="button" class="ref-retry" data-do="retry-ref" data-value="'+index+'" aria-label="'+escapeHTML(t('重试'))+'" title="'+escapeHTML(t('重试'))+'">'+icon('retry')+'</button>'
        :'';
      const busy=state==='uploading'?'<span class="ref-spinner" aria-hidden="true"></span>':'';
      const iconName=state==='error'?'alert':'file';
      return '<span class="ref-chip ref-file is-'+state+'" role="group" aria-label="'+escapeHTML(title)+'" title="'+escapeHTML(title)+'"'+(state==='uploading'?' aria-busy="true"':'')+'><span class="ref-chip-icon">'+icon(iconName)+'</span><span class="ref-chip-name">'+escapeHTML(name)+'</span>'+busy+retry+remove+'</span>';
    }
    const src=state==='ready'&&ref.path?'/api/files?path='+encodeURIComponent(ref.path):(ref.objectUrl||'');
    const previewImage=src
      ?'<img src="'+escapeHTML(src)+'" alt="'+escapeHTML(name)+'" decoding="async">'
      :'<span class="attachment-fallback" aria-hidden="true">'+icon('file')+'</span>';
    const ready=state==='ready'&&ref.path;
    const preview=ready
      ?'<button type="button" class="attachment-preview" data-do="user-image" data-value="'+escapeHTML(ref.path)+'" aria-label="'+escapeHTML(t('预览图片 {name}',{name}))+'">'+previewImage+'</button>'
      :'<span class="attachment-preview" aria-hidden="true">'+previewImage+'</span>';
    const overlay=state==='uploading'
      ?'<span class="attachment-overlay" aria-hidden="true"><span class="attachment-spinner"></span></span>'
      :state==='error'
        ?'<span class="attachment-overlay is-error" aria-hidden="true">'+icon('alert')+'</span>'
        :'';
    const retry=state==='error'
      ?'<button type="button" class="attachment-retry" data-do="retry-ref" data-value="'+index+'" aria-label="'+escapeHTML(t('重试'))+'" title="'+escapeHTML(t('重试'))+'">'+icon('retry')+'</button>'
      :'';
    return '<div class="ref-image is-'+state+'" role="group" aria-label="'+escapeHTML(title)+'" title="'+escapeHTML(title)+'"'+(state==='uploading'?' aria-busy="true"':'')+'>'+preview+overlay+retry+remove+'</div>';
  }).join('');
}
document.addEventListener('approval-demo',()=>{ $('interaction').innerHTML='<div class="interaction"><h3>'+t('允许执行 Shell？')+'</h3><p>python3 check_layout.py</p><div class="actions">'+button('reject-tool',t('拒绝'),undefined,'secondary')+button('approve-tool',t('允许本次'),undefined,'primary')+'</div></div>'; });
document.addEventListener('submit',event=>{
  event.preventDefault();
  const form=event.target,data=new FormData(form);
  if(typeof handleSettingsPageSubmit==='function'&&handleSettingsPageSubmit(form,data))return;
  switch(form.id) {
    case 'composer':noteSlashModelSelection($('prompt').value);send();break;
    case 'providerForm': Object.assign(providers[providerIndex],{name:data.get('name'),url:data.get('url'),protocol:data.get('protocol'),key:data.get('key')});renderSettings();if(onboardingStep==='provider'){closeDialog();$('onboarding').hidden=true;onboardingStep='';try{localStorage.setItem('budian-onboarded','true');}catch{}if(typeof window.maybeAutoCheckUpdates==='function')setTimeout(()=>window.maybeAutoCheckUpdates(),300);}toast(t('已保存'));break;
    case 'modelForm': {const p=providers[providerIndex],index=Number(form.dataset.index),name=data.get('name');if(index===-1)p.models.push(name);else p.models[index]=name;Object.assign(configFor(name),{context:Number(data.get('context')),image:data.has('image'),search:data.has('search'),efforts:[...efforts]});renderSettings();toast(t('模型配置已保存'));break;}
    case 'workspacePathForm': {
      const raw=String(data.get('path')||'').trim();
      // 浏览器回退的手动输入仍要求绝对路径（桌面端原生选择器返回的路径不经过这里）。
      if(!raw.startsWith('/')){toast(t('请输入绝对路径'));$('workspacePath')?.focus();break;}
      applyWorkspacePath(raw);break;
    }
    case 'workspaceForm': current().workspace=data.get('name');$('workspaceStatus').textContent=data.get('name');textPreview=null;notifyActiveSession();closeDialog();renderFeed();break;
    case 'workspaceCreateForm': {
      const rawPath=String(data.get('path')||'').trim();
      if(!rawPath)break;
      fetch('/api/workspaces',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:rawPath,create:true})})
        .then(response=>response.json().then(body=>({ok:response.ok,body})))
        .then(({ok,body})=>{
          if(!ok){toast(t('创建失败：{detail}',{detail:body.detail||t('未知错误')}));return;}
          addWorkspaceName(body.path||rawPath);
          homeWorkspace=body.path||rawPath;
          window.budianWorkspacePath=body.path||rawPath;
          closeDialog();renderStrip();renderSessions();toast(t(body.created?'已创建：{path}':'已选择：{path}',{path:homeWorkspace}));
        })
        .catch(()=>toast(t('创建失败：无法连接后端')));
      break;
    }
    case 'renameForm': {const target=sessions.find(s=>s.id===form.dataset.id);target.name=String(data.get('name')||target.name);closeDialog();renderFeed();renderSessions();if(!current()?.demo)patchSession(target.id,{title:target.name});break;}
    case 'goalForm': {
      const nextGoal=String(data.get('goal')||'').trim();
      if(!nextGoal){$('goalText')?.focus();break;}
      const bridgeLive=Boolean(window.__budianApiBridge&&typeof window.send==='function'&&String(window.send).includes('bridgeSend'))&&!current()?.demo;
      if(bridgeLive){
        // REST 语义：draft/active 目标 → edit；无目标 / 暂停 / 完成 / 删除 → start 新建并激活。
        (async()=>{
          if(isHome){
            try{const created=await newSession();if(!created||isHome||active!==created)return;}
            catch(error){toast(t('无法创建会话以设定目标'));return;}
          }
          if(!bridgeGoalSid()){toast(t('当前会话未连接后端，目标操作不可用'));return;}
          const goal=currentGoalRecord();
          const payload=await postGoalAction(goal&&(goal.status==='draft'||goal.status==='active')?'edit':'start',nextGoal);
          if(payload)closeDialog();
        })();
        break;
      }
      goalActive=true;goalPaused=false;goalText=nextGoal;closeDialog();renderStrip();renderInspector();$('prompt').value=t('请按这个新目标继续：\n{goal}',{goal:nextGoal});resizePrompt();send();break;
    }
    case 'questionForm': {
      saveQuestionAnswer();advanceQuestion();
      break;
    }
    case 'agentForm': {
      const agent=selectedAgentRecord();
      const text=String(data.get('message')||'').trim();
      if(!agent||!text)break;
      if(current().demo){
        if(agent.status!=='running')break;
        if(!agent.messages)agent.messages=[];
        agent.messages.push(text);
        renderInspector();
        break;
      }
      const sid=bridgeGoalSid();
      const agentId=agent.id||agent.agent_id;
      if(!sid||!agentId){toast(t('当前会话未连接后端'));break;}
      (async()=>{
        try{
          const headers={'Content-Type':'application/json'};
          const res=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/agents/'+encodeURIComponent(agentId)+'/message',{method:'POST',headers,body:JSON.stringify({text})});
          const payload=await res.json().catch(()=>({}));
          if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
          toast(payload.status==='queued'?t('消息已排队，子代理下一轮收到'):t('子代理已被唤醒'));
          // 消息会进入子会话（排队注入或新 run），失效缓存让面板重拉真实事件。
          agentThreads.delete(String(agentId));
          if(selectedAgent===String(agentId)&&tab==='agent')renderInspector();
        }catch(error){toast(t('发送失败：{message}',{message:error.message}));}
      })();
      break;
    }
  }
});
document.addEventListener('input',event=>{
  const target=event.target;
  if(target&&(target.id==='memoryInstruction'||target.id==='memoryRules'||target.id==='memoryExperience'))updateMemoryDraft(target);
});
document.addEventListener('change',event=>{
  const el=event.target;
  if(el.dataset.task!==undefined){
    const session=current(),index=Number(el.dataset.task);
    if(session?.demo)tasks[index]=el.checked;
    else if(Array.isArray(session?.plan)&&session.plan[index])session.plan[index].status=el.checked?'completed':'pending';
    renderInspector();
  }
  if(el.id==='language')basicSettings.language=el.value;
  if(el.id==='instruction')basicSettings.instruction=el.value;
  if(el.id==='providerSelect'){providerIndex=Number(el.value);renderSettings();}
  if(el.name==='answer')$('customAnswer').hidden=el.value!=='3';
  if(el.id==='effortRange')updatePickerEffort(el.value);
  if(el.id==='agreement')document.querySelector('[data-do="start"]').disabled=!el.checked;
  if(el.id==='theme'){
    document.documentElement.dataset.theme=el.value;
    try{localStorage.setItem('budian-theme',el.value);}catch{}
  }
  if(el.id==='attachment'){document.dispatchEvent(new CustomEvent('budian-files',{detail:Array.from(el.files)}));el.value='';}
  if(el.id==='folder'&&el.files.length){const name=el.files[0].webkitRelativePath.split('/')[0];addWorkspaceName(name);el.value='';}
});
let installedSkills=null;
let installedSkillsLoaded=false;
let installedSkillsLoading=false;
let installedSkillsFailures=0;
let installedSkillsRetryAt=0;
let installedSkillsRetryTimer=null;
let installedSkillsRequest=0;
function installedSkillsRetryDelay(failures){
  const count=Math.max(1,Number(failures)||1);
  return Math.min(30000,1000*2**Math.min(count-1,5));
}
function loadInstalledSkills(force=false){
  if(installedSkillsLoaded||installedSkillsLoading)return;
  if(!force&&installedSkillsFailures>0&&Date.now()<installedSkillsRetryAt)return;
  if(installedSkillsRetryTimer){clearTimeout(installedSkillsRetryTimer);installedSkillsRetryTimer=null;}
  installedSkillsLoading=true;
  const request=++installedSkillsRequest;
  (async()=>{
    let ok=false,list=[];
    try{
      const headers={Accept:'application/json'};
      const res=await fetch('/api/skills',{headers});
      const payload=await res.json().catch(()=>({}));
      if(res.ok&&Array.isArray(payload.skills)){
        ok=true;
        list=payload.skills.map(skill=>skill&&skill.name).filter(Boolean);
      }
    }catch(error){}
    if(request!==installedSkillsRequest)return;
    installedSkillsLoading=false;
    if(ok){
      installedSkills=list;
      installedSkillsLoaded=true;
      installedSkillsFailures=0;
      installedSkillsRetryAt=0;
      if(installedSkillsRetryTimer){clearTimeout(installedSkillsRetryTimer);installedSkillsRetryTimer=null;}
    }else{
      // 失败不能伪装成「已安装空列表」，否则会永久缓存并阻止重试。
      installedSkills=null;
      installedSkillsLoaded=false;
      installedSkillsFailures+=1;
      const delay=installedSkillsRetryDelay(installedSkillsFailures);
      installedSkillsRetryAt=Date.now()+delay;
      if(!installedSkillsRetryTimer){
        installedSkillsRetryTimer=setTimeout(()=>{
          installedSkillsRetryTimer=null;
          loadInstalledSkills(true);
        },delay);
      }
    }
    // 技能列表异步返回后只刷新仍处于引用模式的建议面板：用户已切到 slash/quick 或
    // 已收起面板时，旧请求不能把当前建议覆盖成引用列表。mention 保留 @all 代理组。
    const panel=$('suggestions');
    if(panel&&!panel.hidden){
      const mode=panel.dataset.mode;
      if(mode==='mention'){
        const match=String($('prompt').value||'').match(/@([^\s@]*)$/);
        if(match)renderReferenceSuggestions(match[1],true);
      }else if(mode==='plus'){
        renderReferenceSuggestions('',false);
      }
    }
  })();
}
function renderReferenceSuggestions(query='',includeAgents=false) {
  const term=query.toLowerCase();
  const match=name=>name.toLowerCase().includes(term);
  const demo=Boolean(current()?.demo);
  const plusMode=$('suggestions').dataset.mode==='plus';
  if(!demo)loadInstalledSkills();
  const fileNames=(demo?Object.keys(files):[...new Set((current().messages||[]).flatMap(message=>(Array.isArray(message.tools)?message.tools:[]).map(step=>step.file).filter(Boolean)))]).filter(match);
  const skillNames=(demo?['frontend-design','code-review']:(installedSkills||[])).filter(match);
  const agents=includeAgents?['all',...(current().agents||[]).filter(agent=>agent.status==='running').map(agent=>agent.name)].filter(match):[];
  const group=(title,items,render)=>items.length?'<div class="reference-group-label">'+title+'</div>'+items.map(render).join(''):'';
  $('suggestions').classList.add('reference-suggestions');
  $('suggestions').innerHTML=(!query?'<div class="reference-group-label">'+t('添加')+'</div>'+button('attach-local',icon('paperclip')+'<span>'+t('添加本地文件')+'</span>',undefined,'reference-option reference-local'):'')+
    group(t('文件'),fileNames,name=>button('reference',icon('file')+'<span>'+escapeHTML(name)+'</span>',name,'reference-option'))+
    group('Skill',skillNames,name=>button('reference',icon('spark')+'<span>'+escapeHTML(name)+'</span>',name,'reference-option'))+
    group(t('代理'),agents,name=>button('reference',icon('robot')+'<span>@'+escapeHTML(name)+'</span>',name,'reference-option'))+
    (!fileNames.length&&!query&&!plusMode?'<div class="reference-empty quiet">'+t('工作区暂无可引用文件')+'</div>':'')
    +((!fileNames.length&&!skillNames.length&&!agents.length&&query)?'<div class="reference-empty">'+t('没有找到匹配项')+'</div>':'');
}
function resizePrompt(){
  const prompt=$('prompt');if(!prompt)return;
  prompt.style.height='auto';
  const lineHeight=parseFloat(typeof getComputedStyle==='function'?getComputedStyle(prompt).lineHeight:'')||21;
  const scrollHeight=Number(prompt.scrollHeight);
  if(Number.isFinite(scrollHeight)&&scrollHeight>0){
    prompt.style.height=Math.min(160,Math.round(lineHeight*8),scrollHeight)+'px';
  }
}
$('prompt').addEventListener('input',()=>{
  const text=$('prompt').value;
  const slashMatch=text.match(/^\/([^\s]*)$/);
  const mentionMatch=text.match(/@([^\s]*)$/);
  const quickMatch=text.match(/#([^\s#]*)$/);
  $('suggestions').hidden=!(slashMatch||mentionMatch||quickMatch);
  if(slashMatch){
    const term=slashMatch[1].toLowerCase();
    const commands=slashCommandEntries().filter(([command])=>command.slice(1).toLowerCase().includes(term));
    $('suggestions').classList.add('reference-suggestions');$('suggestions').dataset.mode='slash';
    $('suggestions').innerHTML='<div class="reference-group-label">'+t('快捷命令')+'</div>'+(commands.length?commands.map(([command,description])=>button('slash','<span class="command-copy"><span class="reference-command">'+command+'</span><span class="reference-description">'+description+'</span></span>',command,'reference-option command-option')).join(''):'<div class="reference-empty">'+t('没有找到匹配命令')+'</div>');
  } else if(mentionMatch){ $('suggestions').dataset.mode='mention';renderReferenceSuggestions(mentionMatch[1],true); }
  else if(quickMatch){renderQuickCommandSuggestions(quickMatch[1]);}
  document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');
  updateSendControl();
  resizePrompt();
});
$('prompt').addEventListener('keydown',event=>{
  if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();if($('prompt').value.trim()){noteSlashModelSelection($('prompt').value);send();}}
  if(event.key==='Escape')$('suggestions').hidden=true;
});
document.addEventListener('keydown',event=>{
  if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'){event.preventDefault();document.querySelector('[data-do="new"]').click();}
  const panelTab=event.target.closest?.('.inspector-tab');
  if(panelTab&&(event.key==='ArrowRight'||event.key==='ArrowLeft')){
    event.preventDefault();
    const tabs=[...document.querySelectorAll('.inspector-tab')];
    const index=tabs.indexOf(panelTab),direction=event.key==='ArrowRight'?1:-1;
    const next=tabs[(index+direction+tabs.length)%tabs.length];next?.focus();next?.click();
  }
  const diff=event.target.closest?.('.diff-code[data-do="open-side-diff"]');
  if(diff&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openSideDiff(diff.dataset.value);}
  if(event.key==='Escape'){
    closeStatusPreview();
    const modelOpen=!$('popover').hidden&&$('popover').classList.contains('model-popover');
    const menuWasOpen=!$('popover').hidden;
    closeMenu();
    if(modelOpen)$('modelControl').focus();
    // 手机/窄窗：没有菜单和对话框挡着时，Escape 收左侧抽屉。
    // 否则键盘用户打开抽屉后只能去点背板才能关（实测关不掉）。
    if(!menuWasOpen&&!document.querySelector('dialog[open]')&&
       matchMedia('(max-width:650px)').matches&&!$('app').classList.contains('hide-left')){
      $('app').classList.add('hide-left');
      updateDrawers();
    }
  }
});
const statusHost=document.querySelector('.composer-status');
let statusPreviewPointerDownOpen=false;
// 状态胶囊/队列/输入区高度变化会收缩对话视口：保持贴底的对话继续贴底，
// 避免最后一条消息被裁在胶囊上方；同时同步停靠区实际高度给 CSS。
(function syncComposerDock(){
  const feed=$('feed'),dock=$('composerArea'),stage=$('stage');
  if(!feed||!dock||!stage)return;
  let atBottom=true;
  feed.addEventListener('scroll',()=>{atBottom=isNearScrollEnd(feed,96);},{passive:true});
  const sync=()=>{
    const height=dock.getBoundingClientRect().height;
    stage.style.setProperty('--zd-composer-dock-height',height.toFixed(1)+'px');
    updateScrollBottomButton();
    if(isHome||!atBottom)return;
    if(feed.scrollHeight-feed.clientHeight-feed.scrollTop>1)feed.scrollTop=feed.scrollHeight;
  };
  sync();
  if(typeof ResizeObserver==='function'){
    const observer=new ResizeObserver(sync);
    observer.observe(dock);
    observer.observe(feed);
  }else{
    window.addEventListener('resize',sync);
  }
})();
// 触屏上 focusin 会先于 click 打开浮层；记录按下前状态，避免同一击又被 toggle 逻辑合上。
document.addEventListener('pointerdown',event=>{
  if(event.target.closest('.top-task'))statusPreviewPointerDownOpen=statusPreviewOpen;
},true);
statusHost?.addEventListener('pointerover',event=>{
  if(event.pointerType==='touch')return;
  const chip=event.target.closest&&event.target.closest('.context-chip');
  if(!chip||!statusHost.contains(chip)||statusHoverChip===chip)return;
  statusHoverChip=chip;
  const target=statusPreviewForChip(chip);
  clearTimeout(statusHoverTimer);
  statusHoverTimer=setTimeout(()=>{
    if(document.querySelector('.top-task')?.hidden)return;
    statusPreviewOpen=true;renderStatusPreview(target);document.querySelector('.top-task')?.setAttribute('aria-expanded','true');
  },170);
});
statusHost?.addEventListener('pointerleave',()=>{
  statusHoverChip=null;
  clearTimeout(statusHoverTimer);
  statusHoverTimer=setTimeout(()=>{if(!statusHost.matches(':hover')&&!statusHost.contains(document.activeElement))closeStatusPreview();},220);
});
statusHost?.addEventListener('focusin',event=>{
  if(event.target.closest('.top-task')&&!document.querySelector('.top-task')?.hidden){statusPreviewOpen=true;renderStatusPreview('task');document.querySelector('.top-task')?.setAttribute('aria-expanded','true');}
});
let draggedEffort;
let fileDragDepth=0;
// 只有从系统/浏览器拖入文件时 dataTransfer.types 才包含 'Files'；档位重排是 text/plain，
// 不能触发文件浮层，也不会被这里拦截。
function isFileDrag(event){
  const transfer=event&&event.dataTransfer;
  if(!transfer)return false;
  try{return Array.from(transfer.types||[]).includes('Files');}catch(_){return false;}
}
function closestTarget(event,selector){
  const target=event&&event.target;
  return target&&typeof target.closest==='function'?target.closest(selector):null;
}
function showFileDropOverlay(){
  document.documentElement.dataset.fileDrop='true';
  const overlay=$('fileDropOverlay');
  if(overlay)overlay.setAttribute('aria-hidden','false');
}
function hideFileDropOverlay(){
  fileDragDepth=0;
  delete document.documentElement.dataset.fileDrop;
  const overlay=$('fileDropOverlay');
  if(overlay)overlay.setAttribute('aria-hidden','true');
}
document.addEventListener('dragstart',event=>{
  const target=event&&event.target;
  draggedEffort=target&&target.dataset?target.dataset.effort:undefined;
});
document.addEventListener('dragenter',event=>{
  if(!isFileDrag(event))return;
  fileDragDepth+=1;
  showFileDropOverlay();
});
document.addEventListener('dragover',event=>{
  const effortTarget=closestTarget(event,'[data-effort]');
  if(effortTarget){event.preventDefault();return;}
  if(!isFileDrag(event))return;
  event.preventDefault();
  try{if(event.dataTransfer)event.dataTransfer.dropEffect='copy';}catch(_){}
  showFileDropOverlay();
});
document.addEventListener('dragleave',event=>{
  // 离开窗口时 relatedTarget 为 null；其余情况靠进入/离开计数器判断是否真正离开。
  const leavingWindow=!event||event.relatedTarget===null||event.relatedTarget===undefined;
  fileDragDepth=Math.max(0,fileDragDepth-1);
  if(leavingWindow||fileDragDepth===0)hideFileDropOverlay();
});
document.addEventListener('dragend',()=>{draggedEffort=undefined;hideFileDropOverlay();});
window.addEventListener('blur',hideFileDropOverlay);
document.addEventListener('drop',event=>{
  const effortDrop=closestTarget(event,'[data-effort]');
  if(effortDrop){hideFileDropOverlay();return;} // 交给下面的档位拖拽逻辑，不劫持
  const files=event.dataTransfer&&event.dataTransfer.files?Array.from(event.dataTransfer.files):[];
  if(!files.length){hideFileDropOverlay();return;}
  // 文件可以落在窗口任意位置（侧栏、右栏、设置页或弹窗内），统一加入输入框引用。
  event.preventDefault();
  hideFileDropOverlay();
  document.dispatchEvent(new CustomEvent('budian-files',{detail:files}));
  const input=$('prompt');
  if(input&&typeof input.focus==='function')input.focus();
});
document.addEventListener('drop',event=>{
  const target=closestTarget(event,'[data-effort]');if(!target||!draggedEffort)return;
  event.preventDefault();const to=efforts.indexOf(target.dataset.effort);efforts.splice(efforts.indexOf(draggedEffort),1);efforts.splice(to,0,draggedEffort);
  const nodes=Array.from($('efforts').children);efforts.forEach(e=>$('efforts').append(nodes.find(n=>n.dataset.effort===e)));
});
const SIDEBAR_WIDTH_KEY='budian-sidebar-width';
const SIDEBAR_COLLAPSE_WIDTH=88,SIDEBAR_VIEWPORT_GUTTER=24;
const SIDEBAR_TOUCH_MAX_WIDTH=1100;
function isTouchDevice(){
  return (navigator.maxTouchPoints||0)>0||'ontouchstart' in window;
}
function sidebarResizeBlocked(event){
  return (isTouchDevice()&&innerWidth<=SIDEBAR_TOUCH_MAX_WIDTH)
    || matchMedia('(hover: none)').matches
    || (event&&event.pointerType==='touch');
}
if(sidebarResizeBlocked(null))document.documentElement.classList.add('no-sidebar-resize');
function clampWidth(width,min,max){
  const value=Number(width);
  return Math.round(Math.max(min,Math.min(max,Number.isFinite(value)?value:min)));
}
function sidebarWidthBounds(){
  const min=24;
  return [min,Math.max(min,innerWidth-SIDEBAR_VIEWPORT_GUTTER)];
}
let storedSidebarWidth=NaN;
try{storedSidebarWidth=parseInt(localStorage.getItem(SIDEBAR_WIDTH_KEY),10);}catch(_){}
document.documentElement.style.setProperty('--left',clampWidth(Number.isFinite(storedSidebarWidth)?storedSidebarWidth:264,...sidebarWidthBounds())+'px');
for(const [id,property,min,max,reverse] of [['leftGrip','--left',24,10000,false],['rightGrip','--right',260,500,true]]) {
  const grip=$(id);
  if(!grip)continue;
  grip.addEventListener('pointerdown',event=>{
    if(event.button!==undefined&&event.button!==0)return;
    if(id==='leftGrip'&&(innerWidth<=650||matchMedia('(pointer: coarse)').matches))return;
    if(id==='leftGrip'&&sidebarResizeBlocked(event))return;
    event.preventDefault();
    grip.setPointerCapture(event.pointerId);
    document.body.classList.add('resizing-panel');
    const start=event.clientX;
    const panel=id==='leftGrip'?document.querySelector('.sidebar'):document.querySelector('.inspector');
    const measured=panel&&typeof panel.getBoundingClientRect==='function'?Math.round(panel.getBoundingClientRect().width):0;
    const width=measured>0?measured:parseInt(getComputedStyle(document.documentElement).getPropertyValue(property))||min;
    const [boundMin,boundMax]=id==='leftGrip'?sidebarWidthBounds():[min,max];
    let current=width;
    const move=e=>{
      current=clampWidth(width+(e.clientX-start)*(reverse?-1:1),boundMin,boundMax);
      document.documentElement.style.setProperty(property,current+'px');
    };
    const stop=()=>{
      grip.removeEventListener('pointermove',move);
      grip.removeEventListener('pointerup',stop);
      grip.removeEventListener('pointercancel',stop);
      document.body.classList.remove('resizing-panel');
      if(id==='leftGrip'){
        if(current<SIDEBAR_COLLAPSE_WIDTH){
          document.documentElement.style.setProperty('--left',clampWidth(width,...sidebarWidthBounds())+'px');
          $('app').classList.add('hide-left');
          updateDrawers();
          return;
        }
        try{localStorage.setItem(SIDEBAR_WIDTH_KEY,String(current));}catch(_){}
      }
    };
    grip.addEventListener('pointermove',move);
    grip.addEventListener('pointerup',stop);
    grip.addEventListener('pointercancel',stop);
  });
}
// 任务 B：展开已转入后台的卡片时按需补一次输出（tool.result.content），
// 复用 renderToolDetails 里既有的 shell 输出块，不新增一套输出 UI。
document.addEventListener('toggle',event=>{
  const node=event.target;
  if(!node||!node.classList||!node.classList.contains('run-tool')||!node.open)return;
  const entry=findToolStep(node.dataset.stepId);
  if(!entry||!entry.step.background||entry.step.background.status!=='done')return;
  // 不能因为 step.output 已有内容就跳过：后台任务的 tool.result 只是「已转入后台」
  // 的回执，全文在 shell.completed 里。用 outputFetched 标记是否取过全文。
  if(entry.step.background.outputFetched)return;
  if(entry.step.background.outputLoading)return;
  const session=current();
  if(!session||!session.id)return;
  const bg=entry.step.background;
  bg.outputLoading=true;
  scanShellOutput(session.id,entry.step,toolCallId(entry.step)).then(state=>{
    bg.outputLoading=false;
    if(entry.step.background!==bg||bg.status!=='done')return;
    if(state.terminal)bg.outputFetched=true;
    if(state.output){
      bg.outputFetched=true;
      if(entry.step.output!==state.output){
        entry.step.output=state.output;
        if(current()===session)renderFeed();
      }
    }else if(state.receipt&&!entry.step.output){
      entry.step.output=state.receipt;
      if(current()===session)renderFeed();
    }
  });
},true);
$('app').classList.add('hide-right');
if(innerWidth<=650)$('app').classList.add('hide-left');
window.addEventListener('resize',updateDrawers);
window.addEventListener('resize',positionQuestionOverlay);
// 统计轮询只在页面与右栏都可见时进行；切回前台立即补一次。
document.addEventListener('visibilitychange',()=>{
  syncAgentOverviewPolling();
  syncAgentThreadPolling();
  if(document.visibilityState==='visible'){
    if(tab==='stats')syncSessionStats(true);
    if(statsFloat&&statsFloat.element&&statsFloat.element.isConnected){
      startStatsFloatPolling();
      try{statsFloat.refresh();}catch(e){}
    }
  }else{
    stopSessionStatsPolling();
    stopStatsFloatPolling();
  }
});
// 卡片自带的关闭按钮：收起统计并回到 To Do，避免整栏重绘又把它挂回来。
document.addEventListener('budian:session-stats-close',event=>{
  const variant=event.detail&&event.detail.variant;
  const target=event.target;
  const fromFloat=variant==='floating'||Boolean(target&&(target.classList?.contains('stats-float-host')||target.closest?.('.stats-float-host')));
  if(fromFloat){closeStatsFloat();return;}
  destroySessionStats();
  if(tab==='stats'){tab='task';renderInspector();}
});
(function initScrollBottomButton(){
  const feed=$('feed'),button=$('scrollBottom');
  if(!feed||!button)return;
  feed.addEventListener('scroll',updateScrollBottomButton,{passive:true});
  button.addEventListener('click',scrollFeedToBottom);
  window.addEventListener('resize',updateScrollBottomButton);
})();
icons();renderFeed();updateDrawers();
document.documentElement.dataset.motionReady="true";

try {
  if ($('prompt') && referenceDraftKey === 'home') {
    const storedHomeDraft = typeof window.BudianClientStore?.getDraft === 'function'
      ? window.BudianClientStore.getDraft('home')
      : '';
    // i18n.js 在脚本加载阶段可能已从 sessionStorage 恢复切语言前的草稿；
    // 仅当 ClientStore 有较新的非空草稿时才覆盖，不能拿空值把安全网草稿清掉。
    if (storedHomeDraft) $('prompt').value = storedHomeDraft;
    resizePrompt();
  }
} catch (_) { /* drafts are best effort */ }
window.addEventListener('pagehide', () => {
  try {
    if ($('prompt') && typeof window.BudianClientStore?.setDraft === 'function') {
      window.BudianClientStore.setDraft(referenceDraftKey, $('prompt').value);
    }
  } catch (_) { /* drafts are best effort */ }
});

startApplication();
