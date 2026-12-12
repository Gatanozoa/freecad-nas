import {openMeasurementForm} from './measurement-form.js?v=0.11.0-ios.1';
import {measurementCard} from './measurement-ui.js?v=0.11.0-ios.1';
import {compactViewport,trackChatViewport} from './viewport.js?v=0.11.0-ios.1';
import {connectionCard, icon, taskRecord} from './chat-ui.js?v=0.11.0-ios.1';
import {createPreview} from './preview.js?v=0.11.0-ios.1';
// Conversation state is reconstructed from saved project versions, not browser-only messages.
const thumbnailCache=new Map(); // In-memory only; private model images never enter persistent caches.
export async function loadThumbnail(job,target,current){
  if(!current())return;
  try{
    let url=thumbnailCache.get(job.id);
    if(!url){
      const {mountViewer}=await import('./viewer.js?v=0.11.0-ios.1');
      if(!current())return;
      const staging=document.createElement('div');
      staging.className='thumbnail-stage';
      document.body.append(staging);
      let viewer;
      try{
        viewer=await mountViewer(staging,`/api/jobs/${job.id}/files/model.stl`);
        url=viewer.snapshot();
        thumbnailCache.set(job.id,url);
        if(thumbnailCache.size>24)thumbnailCache.delete(thumbnailCache.keys().next().value);
      }finally{
        viewer?.dispose();
        staging.remove();
      }
    }
    if(current()){
      const image=new Image();
      image.src=url;
      image.alt='第 '+job.version+' 版模型缩略图';
      target.replaceChildren(image);
    }
  }catch{
    if(current()&&target.hasAttribute('data-thumb'))target.textContent='点击预览';
  }
}

const chatPositions = new Map();

export function chatScreen({latest, recent, providers, isCurrent, remember, onSubmitted, api, post, toast, esc, options, stages, active, download}) {
  const host=document.querySelector('#main');
  let disposed=false,timer,uploading=false,sending=false,refreshing=false;
  let signature='',thumbEpoch=0,initialized=!latest,refreshAfterResume=false;
  const scope=latest?.project || 'new';
  const draftKey='zaowu-chat-draft-'+scope;
  let draft={};try{draft=JSON.parse(localStorage.getItem(draftKey)||'{}')}catch{}
  let images=draft.images||[], pending=draft.pending||null;
  const expanded = new Set(chatPositions.get(scope)?.expanded);
  const alive=()=>!disposed && isCurrent();
  host.classList.add('chat-page');host.classList.toggle('chat-home',!latest);
  host.innerHTML=`<section class="chat-shell" aria-label="建模对话">
    <div class="chat-heading"><h1>${latest?esc(latest.name):'新建对话'}</h1>${latest?`<a class="text-link chat-new" href="#new">${icon('new-conversation')}新建对话</a>`:recent?'<a class="text-link chat-recent" href="#recent">最近会话</a>':''}</div>
    <div id="messages" class="messages"><div id="chat-turns" class="chat-turns"></div><div id="chat-feedback" hidden></div></div>
    <div class="composer-dock">
      <div class="composer-shortcuts">
        <button id="demo" class="quiet">运行固定零件测试</button>
        <span id="composer-note" class="field-note" role="status"></span>
      </div>
      <form id="create-form" class="composer">
      <div id="images" class="images" hidden></div>
      <label class="sr-only" for="prompt">描述结构与尺寸</label>
      <textarea id="prompt" maxlength="12000" rows="2" placeholder="说说你的想法，或添加参考图…">${esc(draft.prompt||'')}</textarea>
      <button type="button" id="edit-prompt" class="composer-prompt-trigger" aria-label="编辑建模需求" aria-haspopup="dialog"><span></span></button>
      <div class="composer-tools"><button type="button" id="attach" class="icon-button" aria-label="添加文件或图片" title="添加 JPG、PNG 或 WebP 参考图">${icon('attach')}</button>
        <input id="image-input" type="file" accept="image/jpeg,image/png,image/webp" multiple hidden>
        <label class="sr-only" for="provider">本次使用的模型</label><select id="provider">${options(draft.provider||latest?.provider||providers.find(p=>p.is_default)?.id)}</select>
        <button class="primary send-button" id="generate" aria-label="发送建模需求" title="发送">${icon('send')}</button></div>
    </form>
    </div>
  </section><aside class="chat-sidebar" aria-label="本次建模" hidden></aside>
  <div id="keyboard-editor" class="keyboard-editor" role="dialog" aria-modal="true" aria-label="编辑建模需求" hidden>
    <div class="keyboard-entry">
      <button type="button" id="close-keyboard" aria-label="收起输入栏" title="收起输入栏">${icon('expand')}</button>
      <textarea id="keyboard-prompt" rows="1" maxlength="12000" aria-label="输入想法或问题" placeholder="输入想法或问题…"></textarea>
      <button type="button" class="primary send-button" id="keyboard-send" aria-label="发送建模需求" title="发送">${icon('send')}</button>
    </div>
  </div>`;
  const $=s=>host.querySelector(s), messages=$('#messages'), turns=$('#chat-turns'), feedback=$('#chat-feedback');
  const demoButton=$('#demo');
  const editor=$('#keyboard-editor'), keyboardInput=$('#keyboard-prompt'), prompt=$('#prompt'), trigger=$('#edit-prompt');
  const shell=host.closest('#shell');
  const editorBackground=[$('.chat-shell'),shell.querySelector('header'),shell.querySelector('nav')];
  let editorScroll;
  function scrollToEnd(){messages.scrollTop=messages.scrollHeight}
  function showLatestReply(){
    scrollToEnd();
    // Start long measurement requests at the instructions, with the rest scrollable below.
    const card=turns.lastElementChild?.querySelector('.measurement-card');
    if(!card)return;
    const top=card.getBoundingClientRect().top-messages.getBoundingClientRect().top;
    if(top<8)messages.scrollTop+=top-8;
  }
  function setEditorVisibility(open){
    editor.hidden=!open;
    for(const node of editorBackground)node.inert=open;
    viewport.schedule();
  }
  function openEditor(){
    if(prompt.readOnly)return;
    if(!compactViewport.matches){prompt.focus();return}
    if(!editor.hidden){keyboardInput.focus();return}
    editorScroll={top:messages.scrollTop,atEnd:messages.scrollTop+messages.clientHeight>=messages.scrollHeight-24};
    keyboardInput.value=prompt.value;
    editor.classList.add('keyboard-unmeasured');
    setEditorVisibility(true);
    resizeInput(keyboardInput);
    keyboardInput.focus({preventScroll:true});
    keyboardInput.setSelectionRange(keyboardInput.value.length,keyboardInput.value.length);
  }
  function closeEditor(restoreFocus=true){
    if(editor.hidden)return;
    setEditorVisibility(false);
    if(!restoreFocus)return;
    if(compactViewport.matches)trigger.focus({preventScroll:true});
    if(editorScroll.atEnd)scrollToEnd();else messages.scrollTop=editorScroll.top;
  }
  const viewport=trackChatViewport(editor,closeEditor);
  trigger.onclick=openEditor;
  $('#close-keyboard').onclick=()=>closeEditor();
  editor.onpointerdown=e=>{if(e.target===editor||e.target.closest('button'))e.preventDefault()};
  editor.onclick=e=>{if(e.target===editor)closeEditor()};
  editor.onfocusout=e=>{
    if(!editor.hidden&&!editor.contains(e.relatedTarget))closeEditor();
  };
  editor.onkeydown=e=>{
    if(e.key==='Escape'&&!e.isComposing){e.preventDefault();closeEditor()}
    if(e.key==='Tab'){
      const buttons=[...editor.querySelectorAll('button:not(:disabled), textarea')];
      const end=e.shiftKey?buttons[0]:buttons.at(-1);
      if(document.activeElement===end){e.preventDefault();(e.shiftKey?buttons.at(-1):buttons[0]).focus()}
    }
  };
  function clearFeedback(){feedback.hidden=true;feedback.replaceChildren()}
  function showFailure(message,retry=refresh){
    if(!alive())return;
    if(pending){
      message='暂时无法确认消息是否送达。你的内容已保留。';
      retry=retrySubmission;
    }
    feedback.hidden=false;
    feedback.dataset.request=pending?.request_id||'';
    const target=document.createElement('div');
    feedback.replaceChildren();
    if(pending){
      const bubble=document.createElement('div');
      bubble.className='user-message pending-message';
      bubble.textContent=userText(pending);
      feedback.append(bubble);
    }
    feedback.append(target);
    connectionCard(target,message,retry);
    scrollToEnd();
  }
  const preview=createPreview({isCurrent:alive,toast,esc,download,onContinue:openEditor});
  function newId(){return globalThis.crypto?.randomUUID?.()||Date.now()+'-'+Math.random()}
  function persist(){
    try{localStorage.setItem(draftKey,JSON.stringify({prompt:$('#prompt').value,provider:$('#provider').value,images,pending}))}catch{}
  }
  function resizeInput(input){
    if(!input.offsetWidth){input.style.removeProperty('height');return}
    input.style.height='auto';
    input.style.height=input.scrollHeight+'px';
  }
  function updatePrompt(){
    trigger.firstElementChild.textContent=prompt.value||prompt.placeholder;
    trigger.classList.toggle('placeholder',!prompt.value);
    resizeInput(prompt);
  }
  function controls(){
    const busy=!!latest&&active(latest);
    $('#generate').disabled=!initialized||busy||uploading||sending||!!pending;
    demoButton.disabled=!initialized||busy||uploading||sending||!!pending;
    $('#attach').disabled=uploading||sending||!!pending;
    prompt.readOnly=sending||!!pending;
    keyboardInput.readOnly=prompt.readOnly;
    trigger.disabled=prompt.readOnly;
    $('#keyboard-send').disabled=$('#generate').disabled;
    $('#provider').disabled=!providers.length||sending||!!pending;
    $('#images').querySelectorAll('button').forEach(button=>button.disabled=sending||!!pending);
    $('#composer-note').textContent=uploading?'正在上传…':busy?'任务进行中，可以先写下一步需求':!providers.length&&latest?'请先到设置添加模型':'';
  }
  prompt.oninput=()=>{updatePrompt();persist()};
  keyboardInput.oninput=()=>{
    prompt.value=keyboardInput.value;
    updatePrompt();
    resizeInput(keyboardInput);
    persist();
  };
  $('#provider').onchange=persist;
  function submitFromKeyboard(){
    if(!$('#generate').disabled)submit(false);
  }
  function submitShortcut(e){
    if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing){
      e.preventDefault();
      submitFromKeyboard();
    }
  }
  prompt.onkeydown=keyboardInput.onkeydown=submitShortcut;
  $('#keyboard-send').onclick=submitFromKeyboard;
  $('#attach').onclick=()=>$('#image-input').click();
  $('#image-input').onchange=async e=>{
    uploading=true;controls();
    try{for(const file of e.target.files){
      if(images.length>=4)throw Error('最多添加 4 张参考图');
      if(!['image/jpeg','image/png','image/webp'].includes(file.type))throw Error('目前支持 JPG、PNG、WebP 图片文件；PDF 或 CAD 文件请先转换为图片');
      if(file.size>10*1024*1024)throw Error('每张图片最大 10MB');
      const result=await api('uploads',{method:'POST',raw:true,headers:{'Content-Type':file.type},body:file});
      if(!alive())return;images.push(result.id);persist();renderImages();
    }}catch(error){
      if(alive()){
        if(error.connection)showFailure('图片上传中断。连接恢复后，请重新选择尚未上传的图片。');
        else toast(error.message);
      }
    }finally{if(alive()){uploading=false;e.target.value='';controls()}}
  };
  function renderImages(){
    $('#images').hidden=!images.length;
    $('#images').innerHTML=images.map((img,i)=>`<div class="image-tile"><img src="/api/uploads/${img}" alt="参考图 ${i+1}"><button type="button" data-remove="${i}" aria-label="移除参考图 ${i+1}">移除</button></div>`).join('');
    host.querySelectorAll('[data-remove]').forEach(b=>b.onclick=()=>{images.splice(Number(b.dataset.remove),1);persist();renderImages();controls()});
  }
  async function retrySubmission(){
    if(sending||!pending||!alive())return false;
    const request=pending;
    sending=true;
    controls();
    try{
      const job=await post('jobs',request);
      // A later view may already have recovered the same request.
      try{
        const saved=JSON.parse(localStorage.getItem(draftKey)||'{}');
        if(saved.pending?.request_id===request.request_id){
          if(request.demo){
            delete saved.pending;
            localStorage.setItem(draftKey,JSON.stringify(saved));
          }else localStorage.removeItem(draftKey);
        }
      }catch{}
      if(alive())scrollToEnd();
      onSubmitted(job,alive());
      return true;
    }catch(error){
      if(!alive())return false;
      if(error.connection){
        if(feedback.dataset.request!==request.request_id||feedback.hidden)showFailure('暂时无法确认消息是否送达。你的内容已保留。',retrySubmission);
      }else if(error.status!==401){
        pending=null;
        persist();
        clearFeedback();
        toast(error.message);
      }
      return false;
    }finally{
      sending=false;
      if(alive())controls();
    }
  }
  function submit(demo){
    if(!alive()||!initialized||pending||sending||uploading||(latest&&active(latest)))return;
    const text=$('#prompt').value.trim(),provider=$('#provider').value;
    if(!demo&&!text)return toast('请输入你的想法或问题');
    if(!demo&&!provider)return toast('请到设置中添加模型，然后在下拉框中选择');
    const history=latest?.prompt?.replace(/^(?:\s*原需求\s*[：:]\s*)+/,'')??'';
    const prompt=demo
      ?'创建长60mm、宽30mm、厚5mm的矩形板，中心直径6mm贯穿孔'
      :(latest?'原需求：'+history+'\n本次补充或修改：\n':'')+text;
    pending={prompt,provider,images:demo?[]:[...images],parent:demo?null:latest?.id,demo,request_id:newId()};
    closeEditor();
    persist();
    retrySubmission();
  }
  $('#create-form').onsubmit=e=>{e.preventDefault();submit(false)};demoButton.onclick=()=>submit(true);
  function userText(job){const marker='\n本次补充或修改：\n';return job.parent&&job.prompt.includes(marker)?job.prompt.split(marker).pop():job.prompt}
  function response(job){
    if(active(job))return `<div class="thinking">
      <span class="activity-dot" aria-hidden="true"></span><strong role="status">${esc(job.status==='cancelling'?'正在停止任务':stages[job.stage]||'等待处理')}</strong>
      ${job.status==='cancelling'?'':`<button type="button" class="cancel-task" data-cancel="${job.id}">取消任务</button>`}
    </div>
      ${job.stage==='cad_unavailable'?`<p class="notice error">${esc(job.cad_health?.message||'Sculta 执行端暂未就绪，恢复后会继续。')}</p>`:''}
      ${job.position?`<p class="field-note">前方 ${Math.max(0,job.position-1)} 个任务</p>`:''}`;
    if(job.archived)return `<button class="model-message" data-preview="${job.id}" aria-label="打开第 ${job.version} 版三维预览">
      <span class="model-thumbnail" data-thumb="${job.id}"><span>加载中</span></span>
      <span class="model-caption"><strong>模型已生成 · 第 ${job.version} 版</strong>
      <span class="model-size">${job.report?.dimensions?esc(job.report.dimensions.map(v=>Number(v.toFixed(2))).join(' × '))+' mm':''}</span>
      <span class="preview-link">查看与下载</span></span></button>`;
    if(job.status==='discussion')return `<p class="discussion-reply">${esc(job.plan?.reply||'')}</p>`;
    if(['needs_input','needs_confirmation'].includes(job.status))return measurementCard(job,esc,job.id===latest?.id);
    return `<p>${job.status==='cancelled'?'任务已取消。':job.status==='interrupted'?'任务已中断，请重新发送需求。':'本次生成未完成，可以修改需求后重试。'}</p>${job.error?`<details><summary>查看错误原因</summary><pre>${esc(job.error)}</pre></details>`:''}`;
  }
  async function thumbnails(jobs,epoch){
    for(const job of jobs.filter(j=>j.archived)){
      if(!alive()||epoch!==thumbEpoch)return;
      const target=turns.querySelector(`[data-thumb="${job.id}"]`);
      if(target)await loadThumbnail(job,target,()=>alive()&&epoch===thumbEpoch);
    }
  }
  function emptyConversation() {
    return `<div class="chat-empty">
      <img class="app-mark" src="/static/zaowu.png" alt="" width="84" height="84">
      <h2>今天想做什么零件？</h2>
      ${providers.length
        ? '<p>可以先聊用途，也可以直接发参考图。</p>'
        : '<p>在设置中添加模型，或先用示例零件试一试。</p><a class="text-link" href="#settings">前往设置</a>'}
    </div>`;
  }
  async function refresh(){
    if(!alive()||refreshing)return;
    refreshing=true;
    clearTimeout(timer);
    try{
      let jobs=[];
      if(latest){const all=await api('jobs?project='+encodeURIComponent(latest.project));if(!alive())return;jobs=all;
        if(!jobs.length){location.hash='recent';return}
        latest=jobs.at(-1);remember(latest);
        $('.chat-heading h1').textContent=latest.name;
      }
      if(!latest)await api('session');
      if(!alive())return;
      const sig=JSON.stringify(jobs.map(j=>[j.id,j.status,j.stage,j.position,j.archived,j.error,j.cad_health,j.name,j.plan,j.events]));
      if(sig!==signature){
        const nearBottom=messages.scrollTop+messages.clientHeight>=messages.scrollHeight-160;
        signature=sig;
        for(const record of turns.querySelectorAll('[data-record]')){
          if(record.open)expanded.add(record.dataset.record);else expanded.delete(record.dataset.record);
        }
        const previous = chatPositions.get(scope);
        const firstRender = turns.childElementCount===0;
        turns.innerHTML=jobs.length?jobs.map(job=>{
          const reply=response(job);
          const assistant=job.status==='discussion'?reply:`
            ${active(job)?reply:''}${taskRecord(job,{esc,active},expanded.has(job.id))}${active(job)?'':reply}
            <a class="task-details" href="#detail/${job.id}">任务详情 · 查看版本</a>`;
          return `<article class="chat-turn"><div class="user-message"><p>${esc(userText(job))}</p>${job.images.length?`<div class="message-images">${job.images.map((img,i)=>`<a href="/api/uploads/${img}" target="_blank" rel="noopener"><img src="/api/uploads/${img}" alt="参考图 ${i+1}"></a>`).join('')}</div>`:''}</div><div class="assistant-message">${assistant}</div></article>`;
        }).join(''):emptyConversation();
        const welcome=turns.querySelector('.chat-empty');
        if(welcome)welcome.append(demoButton);
        const editMeasurements=turns.querySelector('[data-edit-measurements]');
        if(editMeasurements)editMeasurements.onclick=async()=>{
          const job=latest;
          editMeasurements.disabled=true;
          try{
            await openMeasurementForm(host,job,async values=>{
              if(!alive()||latest?.id!==job.id)throw Error('请打开最新的尺寸卡片');
              if(pending||sending||uploading)throw Error('请等当前消息或附件发送完成');
              const confirmed=await post('jobs/'+job.id+'/confirm-dimensions',{values,revision:job.updated});
              if(alive())scrollToEnd();
              if(confirmed.id!==job.id)onSubmitted(confirmed,alive());
              else if(alive())await refresh();
            });
          }catch(error){if(alive())toast('尺寸卡片加载失败，可在会话中填写尺寸。')}
          finally{editMeasurements.disabled=false}
        };
        host.querySelectorAll('[data-preview]').forEach(b=>b.onclick=()=>preview.open(jobs.find(j=>j.id===b.dataset.preview)));
        turns.querySelectorAll('[data-cancel]').forEach(b=>b.onclick=()=>jobAction(b,b.dataset.cancel,'cancel'));
        thumbnails(jobs,++thumbEpoch).catch(()=>{});
        if(firstRender)preview.restore(jobs);
        if(firstRender&&previous&&previous.jobId===latest?.id&&!previous.atEnd)messages.scrollTop=previous.scrollTop;
        else if((firstRender||nearBottom)&&jobs.length)showLatestReply();
      }
      const sidebar=host.querySelector('.chat-sidebar');
      const model=latest?.status==='discussion'?jobs.filter(job=>job.archived).at(-1):latest;
      sidebar.hidden=!model;
      if(model){sidebar.innerHTML=`<h2>本次建模</h2><span class="pill">第 ${model.version} 版 · ${esc(stages[model.stage]||model.status)}</span>${model.report?.dimensions?`<div class="panel"><h3>实际尺寸</h3><p class="muted">${esc(model.report.dimensions.map(v=>Number(v.toFixed(2))).join(' × '))} mm</p></div>`:''}${model.archived?'<button class="primary" id="sidebar-preview">打开三维预览</button>':''}<a class="text-link" href="#detail/${model.id}">查看任务详情 <svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg></a>`;sidebar.querySelector('#sidebar-preview')?.addEventListener('click',()=>preview.open(model))}
      initialized=true;
      if(!pending)clearFeedback();
      controls();
      if(latest&&active(latest)&&!document.hidden)timer=setTimeout(refresh,2500);
    }catch(error){
      if(!alive())return;
      if(error.connection){
        if(feedback.hidden)showFailure('暂时无法获取会话或任务状态。已有需求和任务已保留。');
      }else toast(error.message);
    }finally{
      refreshing=false;
      if(refreshAfterResume){
        refreshAfterResume=false;
        refreshOnResume();
      }
    }
  }
  function refreshOnResume(){
    if(!latest||document.hidden||!alive())return;
    if(refreshing)refreshAfterResume=true;
    else refresh();
  }
  function onVisibilityChange(){
    if(document.hidden)clearTimeout(timer);
    else refreshOnResume();
  }
  function onPageShow(event){
    if(event.persisted)refreshOnResume();
  }
  async function jobAction(button,id,action){
    button.disabled=true;
    try{
      await post('jobs/'+id+'/'+action,{});
      if(alive())await refresh();
    }catch(error){
      if(!alive())return;
      if(error.connection)showFailure('暂时无法确认这项操作是否送达。请先核对任务状态。');
      else toast(error.message);
    }finally{button.disabled=false}
  }
  updatePrompt();renderImages();controls();
  if(pending)showFailure('暂时无法确认消息是否送达。你的内容已保留。',retrySubmission);
  document.addEventListener('visibilitychange',onVisibilityChange);
  window.addEventListener('pageshow',onPageShow);
  refresh();
  return ()=>{
    document.removeEventListener('visibilitychange',onVisibilityChange);
    window.removeEventListener('pageshow',onPageShow);
    if(signature)chatPositions.set(scope,{
      jobId:latest?.id,
      expanded:new Set([...turns.querySelectorAll('[data-record][open]')].map(node=>node.dataset.record)),
      scrollTop:messages.scrollTop,atEnd:messages.scrollTop+messages.clientHeight>=messages.scrollHeight-24
    });
    host.querySelector('.dimension-editor[open]')?.close();
    closeEditor(false);viewport.dispose();disposed=true;clearTimeout(timer);++thumbEpoch;preview.dispose();
    host.classList.remove('chat-page','chat-home');
  };
}
