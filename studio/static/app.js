"use strict";
const $ = id => document.getElementById(id);
const pretty = value => JSON.stringify(value, null, 2);
const groups = {world:"世界观", scenes:"场景", characters:"角色"};
const labels = {
  name:["角色名称",1,"游戏中显示的名字"],
  persona:["身份与背景",6,"经历、关系与已知信息"],
  personality:["初始性格",3,"性格特征与行为偏好"],
  speech_example:["台词示例",3,"选填 · 用一句话体现角色口吻"],
  description:["描述",12,""]
};
const icons = {
  world:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M3 12h18 M12 3q-8 9 0 18q8-9 0-18",
  scenes:"M12 22S4 14 4 10a8 8 0 1 1 16 0c0 4-8 12-8 12 M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  characters:"M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21v-2a8 6 0 0 1 16 0v2"
};
let items, current, draft, dirty=false, creating, offline, saving=false;
const byGroup = group => items.filter(i=>i.group===group);
const display = i => i.data.name || (i.group==="world"?"世界设定":i.key);
function notice(text,error=false){
  $("notice").textContent=text;
  $("notice").classList.toggle("error",error);
}
function changed(value=true){
  dirty=value;
  $("save").disabled=!dirty||saving;
  notice(value?"有未保存的修改。接口调试使用已保存的配置。":"");
}
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=true}};
function canLeave(){
  return !saving && (!dirty || confirm("放弃未保存的修改？"));
}
function renderNavigation(){
  $("tree").replaceChildren();
  for(const [group,label] of Object.entries(groups)){
    const row=document.createElement("div");
    row.className="row";
    row.textContent=label+"　"+byGroup(group).length;
    if(group!=="world"){
      const add=document.createElement("button");
      add.textContent="＋";
      add.title="新建"+label;
      add.onclick=()=>{
        creating=group;
        $("newTitle").textContent=add.title;
        $("newKey").value="";
        $("dialog").showModal();
      };
      row.append(add);
    }
    $("tree").append(row);
    for(const item of byGroup(group)){
      const button=document.createElement("button");
      button.innerHTML='<svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.7"><path d="'+icons[group]+'"/></svg>';
      button.append(display(item));
      button.title=item.key;
      if(item===current) button.className="selected";
      button.onclick=()=>{if(item!==current&&canLeave()) openItem(item)};
      $("tree").append(button);
    }
  }
}
function field(parent,title,rows,tip="",options=null){
  const label=document.createElement("label");
  label.append(title);
  const help=document.createElement("small");
  help.textContent=tip;
  const el=document.createElement(options?"select":rows===1?"input":"textarea");
  if(options) for(const [key,text] of options) el.add(new Option(text,key));
  if(el.tagName==="TEXTAREA") el.rows=rows;
  label.append(help,el);
  parent.append(label);
  return el;
}
function storyEditor(parent){
  const add=document.createElement("button");
  add.textContent="＋ 添加角色故事";
  parent.append(add);
  function render(entry,open=false){
    const panel=document.createElement("details");
    const title=document.createElement("summary");
    panel.open=open;
    panel.append(title);
    const refreshTitle=()=>{title.textContent="角色故事 · "+(entry.text?.slice(0,24)||entry.id)};
    refreshTitle();
    const text=field(panel,"个人经历",4,"仅本人按话题回忆，最多 600 字");
    text.value=entry.text??"";
    text.oninput=()=>{entry.text=text.value;refreshTitle();changed()};
    for(const [key,label] of Object.entries({regions:"地区",people:"人物",events:"事件",eras:"历史时期"})){
      const tags=field(panel,label,1,"多个标签用逗号分隔");
      tags.value=(entry[key]??[]).join("，");
      tags.oninput=()=>{entry[key]=tags.value.split(/[,，]/).map(s=>s.trim()).filter(Boolean);changed()};
    }
    const visibility=field(panel,"状态",1,"",[["self","本人可回忆"],["draft","草稿"]]);
    visibility.value=entry.visibility??"self";
    visibility.onchange=()=>{entry.visibility=visibility.value;changed()};
    const decay=field(panel,"衰减比例",1,"0 到 1，默认 0.35");
    decay.type="number";
    decay.step="any";
    decay.value=entry.decay??0.35;
    decay.oninput=()=>{
      if(decay.value==="")delete entry.decay;
      else entry.decay=decay.valueAsNumber;
      changed();
    };
    const remove=document.createElement("button");
    remove.textContent="移除这段故事";
    remove.onclick=()=>{draft.story.splice(draft.story.indexOf(entry),1);panel.remove();changed()};
    panel.append(remove);
    add.before(panel);
    if(open)text.focus();
  }
  for(const entry of draft.story??[])render(entry);
  add.onclick=()=>{
    const entry={id:crypto.randomUUID(),text:""};
    draft.story??=[];
    draft.story.push(entry);
    render(entry,true);
    changed();
  };
}
function editor(json){
  if(!json&&current.group==="characters"&&draft.story!==undefined){
    if(!Array.isArray(draft.story)||draft.story.some(entry=>!entry||typeof entry.text!=="string"||
      ["regions","people","events","eras"].some(key=>key in entry&&!Array.isArray(entry[key])))){
      notice("请在 JSON 中检查角色故事的正文和标签格式。",true);
      return;
    }
  }
  $("fields").hidden=json;
  $("source").hidden=!json;
  $("formTab").classList.toggle("active",!json);
  $("jsonTab").classList.toggle("active",json);
  if(json){$("source").value=pretty(draft);return}
  $("fields").replaceChildren();
  const keys=current.group==="characters"?["name","persona","personality","speech_example"]:["description"];
  for(const key of keys){
    const [title,rows,tip]=labels[key];
    const input=field($("fields"),key==="description"?groups[current.group]+"描述":title,rows,tip);
    input.value=draft[key]??"";
    input.oninput=()=>{draft[key]=input.value;changed()};
  }
  if(current.group==="characters")storyEditor($("fields"));
}
function parseSource(){
  if($("source").hidden) return true;
  try{
    const data=JSON.parse($("source").value);
    if(!data||typeof data!=="object"||Array.isArray(data))throw Error("配置必须是 JSON 对象");
    draft=data;
    return true;
  }catch(e){notice(e.message,true);return false}
}
$("jsonTab").onclick=()=>{if($("source").hidden) editor(true)};
$("formTab").onclick=()=>{if(parseSource()) editor(false)};
$("source").oninput=()=>changed();
function openItem(item){
  current=item;
  draft=structuredClone(item.data);
  $("title").textContent=display(item);
  $("crumb").textContent=groups[item.group];
  $("path").textContent="config/"+$("game").textContent+"/"+(item.group==="world"?"":item.group+"/")+item.key+".json";
  renderNavigation();
  editor(false);
  changed(item.version===null);
  if(item.version){
    if(item.group==="characters") $("character").value=item.key;
    if(item.group==="scenes") $("scene").value=item.key;
    refresh();
  }
}
$("reset").onclick=()=>{if(canLeave())openItem(current.version?current:items[0])};
$("cancel").onclick=()=>$("dialog").close();
$("create").onsubmit=e=>{
  e.preventDefault();
  const key=$("newKey").value.trim();
  if(!/^[\p{L}\p{N}_-]{1,64}$/u.test(key)||byGroup(creating).some(i=>i.key.toLowerCase()===key.toLowerCase()))
    return alert("请使用未占用的 ID，只能包含文字、数字、下划线和短横线。");
  if(!canLeave())return;
  $("dialog").close();
  openItem({group:creating,key,version:null,data:{}});
};
async function request(path,init){
  const res=await fetch(path,init);
  const text=await res.text();
  let data;
  try{data=JSON.parse(text)}catch{throw Error(res.status+" "+text)}
  if(!res.ok)throw Error(res.status+" "+(typeof data.detail==="string"?data.detail:pretty(data)));
  return data;
}
$("save").onclick=async()=>{
  if(!parseSource()||saving)return;
  saving=true;

  $("save").disabled=true;
  $("fields").inert=$("source").inert=true;
  try{
    const result=await request("/studio/config",{method:"PUT",headers:{"Content-Type":"application/json","X-NPC-Studio":"1"},body:JSON.stringify({...current,data:draft})});
    if(!current.version)items.push(current);
    Object.assign(current,{data:draft,version:result.version});
    selectors();
    openItem(current);
    notice(offline?"已写入配置文件。":"已保存，本工作台的 NPC 服务已更新。");
  }catch(e){notice(e.message,true)}
  finally{
    saving=false;
    $("save").disabled=!dirty;
    $("fields").inert=$("source").inert=false;
  }
};

const inputs={
  message:["玩家消息",3,"例如，今天还能过河吗？"],
  player_returned:["玩家刚刚返回",1,"",[[false,"否"],[true,"是"]]],
  event:["发生的事件",2,"描述角色经历的事情"],
  character_ids:["接收角色",2,"以逗号或换行分隔角色 ID；输入 all 表示全部角色"],
  key:["标识 key",1,"同一事件或线索使用相同的 key"],
  clue:["隐藏线索",2,"满足条件后才可透露的信息"],
  willingness:["透露意愿",1,"",[[0,"0 · 被问及时说"],[1,"1 · 可以暗示"],[2,"2 · 可以主动说"]]],
  disclose_when:["透露条件",2,"例如，玩家询问酒的年份"],
  memory_event:["持有变化",2,"只写持有变化，具体经过用事件记录"],
  mode:["结束方式",1,"",[["optional","由角色决定"],["required","必须告别"]]],
  reason:["结束原因",2],
  boundary:["玩家状态",1,"",[["left","离开"],["returned","返回"]]],
  description:["决策问题",2,"例如，是否接受玩家的报价？"],
  options:["可选行为",3,"每行一个选项，编号从 1 开始"],
  request_id:["行为请求 ID",1,"与对应的行为选择共用"],
  enabled:["发言和行为参考状态",1,"",[["","保持当前设置"],["true","开启"],["false","关闭"]]],
  values:["状态数值",3,"例如 {\"low_mood\":5}"],
  base_revision:["基准版本",1,"接受调整建议时填入返回的 base_revision"],
  feedback:["实际结果",3,"描述游戏结算后的结果"]
};
const operations={
  "chat/message":["发送消息","message","player_returned"],
  "chat/message/stream":["发送消息（思考或回忆）","message","player_returned"],
  "chat/accost":["主动搭话","player_returned"],
  "chat/wrapup":["结束对话","mode","reason?","message?","player_returned"],
  "chat/session/open":["开启会话"],
  "chat/session/active":["查询活跃会话"],
  "chat/session/close":["封存会话"],
  "chat/idle":["记录事件","key","event"],
  "chat/idle/broadcast":["广播事件","character_ids","key","event"],
  "chat/lead":["添加线索","key","event","clue","willingness","disclose_when","memory_event?"],
  "chat/lead/status":["查询线索透露状态"],
  "chat/lead/remove":["移除线索","key","memory_event?"],
  "chat/slot":["离开与返回","boundary"],
  "behavior/choose":["行为选择","description","options"],
  "behavior/feedback":["行为反馈","request_id","feedback"],
  "behavior/history":["查看行为记录"],
  "state":["查看当前状态"],
  "state/set":["设置状态","enabled?","values?","base_revision?"],
  "state/adjust":["建议状态调整","event"],
  "evolution/compress":["压缩记忆"],
  "evolution/personality":["演化性格","event"],
  "evolution/learn":["学习经验"]
};
const op=()=>$("operation").value;
const sessionOps=new Set(["chat/message","chat/message/stream","chat/accost","chat/wrapup","chat/session/open","chat/session/close"]);
const decisions=new Map();
const identity=data=>JSON.stringify([data.player_id,data.character_id]);
const uid=()=>crypto.randomUUID();
let requestId=uid(), busy=false;
function selectors(){
  for(const id of ["character","scene"]){
    const select=$(id), old=select.value;
    select.replaceChildren();
    for(const i of byGroup(id+"s"))select.add(new Option(id==="character"?display(i)+" · "+i.key:i.key,i.key));
    if([...select.options].some(o=>o.value===old))select.value=old;
  }
}
function params(){
  $("params").replaceChildren();
  $("character").disabled=op()==="chat/idle/broadcast";
  $("clock").hidden=!op().startsWith("chat/")||["chat/session/active","chat/lead/status"].includes(op());
  $("minute").disabled=$("clock").hidden;
  $("scene").disabled=$("clock").hidden&&!["behavior/choose","state/adjust"].includes(op());
  $("sessionField").hidden=!sessionOps.has(op());
  $("sessionId").disabled=$("sessionField").hidden;
  $("sessionId").required=["chat/session/open","chat/session/close"].includes(op());
  for(const spec of operations[op()].slice(1)){
    const key=spec.replace("?","");
    const [label,rows,tip,values]=inputs[key];
    const el=field($("params"),label,rows,spec.endsWith("?")?"选填":"",values);
    el.name=key;
    el.required=!spec.endsWith("?");
    if(tip)el.placeholder=tip;
    if(key==="options")el.value="接受\n拒绝";
    if(key==="character_ids")el.value=$("character").value;
    if(key==="base_revision"){
      el.type="number";
      el.min="0";
    }
    if(key==="values")el.oninput=()=>{
      try{
        const value=el.value.trim()?JSON.parse(el.value):{};
        if(!value||typeof value!=="object"||Array.isArray(value))throw new Error();
        el.setCustomValidity("");
      }catch{
        el.setCustomValidity("请输入 JSON 对象，例如 {\"low_mood\":5}");
      }
    };
    if(key==="memory_event")el.title=tip;
  }
  refresh();
}
function prepare(){
  const data={player_id:$("player").value.trim()};
  if(!$("character").disabled)data.character_id=$("character").value;
  const action=op(), get=["behavior/history","state","chat/session/active","chat/lead/status"].includes(action);
  if(!get&&!action.startsWith("state/"))data.request_id=requestId;
  if(action==="chat/session/active")data.include_dialogue=true;
  if(!$("scene").disabled)data.scene_id=$("scene").value;
  if(!$("minute").disabled)data.game_minute=Number($("minute").value);
  if(!$("sessionId").disabled&&$("sessionId").value.trim())data.session_id=$("sessionId").value.trim();
  for(const el of $("params").querySelectorAll("[name]")){
    const value=el.value.trim();
    if(!el.required&&!value)continue;
    if(el.name==="options")data.options=value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean).map((description,index)=>({key:index+1,description}));
    else if(el.name==="character_ids")data.character_ids=value==="all"?"all":value.split(/[,，\r\n]+/).map(x=>x.trim()).filter(Boolean);
    else if(el.name==="willingness")data.willingness=Number(value);
    else if(el.name==="player_returned")data.player_returned=value==="true";
    else if(el.name==="enabled")data.enabled=value==="true";
    else if(el.name==="base_revision")data.base_revision=Number(value);
    else if(el.name==="values"){
      if(el.validity.valid)data.values=JSON.parse(value);
    }
    else data[el.name]=value;
  }
  const path="/npc/"+action+(get?"?"+new URLSearchParams(data):"");
  return {path,data,method:get?"GET":"POST"};
}
function refresh(){
  requestId=uid();
  const id=$("params").querySelector('[name="request_id"]');
  if(id)id.value=decisions.get(identity(prepare().data))||"";
  preview();
}
function preview(){
  const {method,path,data}=prepare();
  $("endpoint").textContent=method+"  "+path;
  $("preview").textContent=method==="GET"?path:pretty(data);
}
$("api").oninput=e=>{
  if(e.target===$("operation"))return;
  if(["player","character"].includes(e.target.id))refresh();
  else {requestId=uid();preview()}
};
$("operation").onchange=params;
$("fresh").onclick=()=>{
  $("player").value="studio-"+uid().slice(0,12);
  $("minute").value=0;
  $("sessionId").value="";
  refresh();
};
$("copy").onclick=async()=>{
  try{
    await navigator.clipboard.writeText($("preview").textContent);
    $("copy").textContent="已复制";
  }catch{$("copy").textContent="请从预览复制"}
  setTimeout(()=>$("copy").textContent="复制请求",1600);
};
$("clear").onclick=()=>$("logs").replaceChildren();
async function streamReply(path,data,onDecision){
  const response=await fetch(path,{
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)
  });
  if(!response.ok)throw new Error(await response.text());
  let pending="";
  for await(const chunk of response.body.pipeThrough(new TextDecoderStream())){
    const lines=(pending+chunk).split("\n");
    pending=lines.pop();
    for(const line of lines){
      if(!line.trim())continue;
      const event=JSON.parse(line);
      if(event.type==="decision")onDecision(event);
      if(event.type==="error")throw new Error(event.status+" "+(typeof event.detail==="string"?event.detail:pretty(event.detail)));
      if(event.type==="result")return event.result;
    }
  }
  throw new Error("连接已结束，未收到正式回复");
}
$("api").onsubmit=async e=>{
  e.preventDefault();
  if(offline||busy)return;
  const {method,path,data}=prepare(), action=op();
  const entry=document.createElement("details"), head=document.createElement("summary"), body=document.createElement("pre");
  const target=action==="chat/idle/broadcast"?(data.character_ids==="all"?"全部角色":data.character_ids.join("、")):data.character_id;
  const label=operations[action][0]+" · "+target;
  entry.open=true;
  entry.append(head,body);
  $("logs").prepend(entry);
  head.textContent=label+" · 请求中…";
  busy=true;
  $("api").inert=true;
  $("send").disabled=true;
  $("fresh").disabled=true;
  let decision;
  const requestDetails="\n\n请求\n"+pretty(data);
  try{
    const result=action==="chat/message/stream"
      ? await streamReply(path,data,event=>{
          decision=event;
          if(event.prelude)head.textContent=label+" · "+event.prelude;
          body.textContent=pretty(event)+requestDetails;
        })
      : await request(path,method==="GET"?{}:{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    const incomplete=action==="chat/idle/broadcast"&&!result.recorded;
    head.textContent=label+(incomplete?" · 未全部成功（可原样重试）":" · 成功");
    if(incomplete)head.className="error";
    body.textContent=pretty(decision?{decision,result}:result)+requestDetails;
    if(action==="behavior/choose")decisions.set(identity(data),data.request_id);
    if(action==="chat/session/active"){
      $("sessionId").value=result.session?.session_id??"";
      if(result.session&&[...$("scene").options].some(o=>o.value===result.session.scene_id))
        $("scene").value=result.session.scene_id;
      if(result.latest_game_minute!==null)
        $("minute").value=Math.max(Number($("minute").value),result.latest_game_minute);
    }
    if(action==="chat/message"||action==="chat/message/stream")$("params").querySelector("textarea").value="";
    if(!incomplete)requestId=uid();
    preview();
  }catch(err){
    head.textContent=label+" · 失败";
    head.className="error";
    body.textContent=err.message+(decision?"\n\n"+pretty(decision):"")+requestDetails;
  }finally{
    busy=false;
    $("api").inert=false;
    $("send").disabled=false;
    $("fresh").disabled=false;
  }
};
async function init(){
  const config=await request("/studio/config");
  items=config.items;
  offline=config.offline;
  $("game").textContent=config.game;
  $("status").textContent=offline?"● 离线编辑":"● 服务在线";
  $("status").classList.toggle("off",offline);
  $("hint").textContent=offline?"离线模式可预览和复制请求。联网调试请去掉 --offline 重新启动。":"请求会写入真实存档，调用模型可能产生费用。";
  $("send").disabled=offline;
  $("player").value="studio-"+uid().slice(0,12);
  for(const [name,title] of Object.entries({chat:"对话与事件",behavior:"行为",state:"NPC 状态",evolution:"演化"})){
    const group=document.createElement("optgroup");
    group.label=title;
    for(const [key,[label]] of Object.entries(operations))if(key===name||key.startsWith(name+"/"))group.append(new Option(label,key));
    $("operation").append(group);
  }
  selectors();
  params();
  const initial=byGroup("characters").find(i=>i.data.speech_example)||byGroup("characters")[0]||items[0];
  const scene=byGroup("scenes").find(i=>i.key==="tavern");
  if(scene)$("scene").value=scene.key;
  openItem(initial);
}
init().catch(e=>notice(e.message,true));

