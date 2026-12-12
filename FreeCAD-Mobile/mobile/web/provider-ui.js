const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

export async function providerScreen({id,api,toast,isCurrent=()=>true}){
  const list=await api('providers'),p=list.find(x=>x.id===id)||{};
  if(!isCurrent())return;
  if(id!=='new'&&!p.id)throw Error('模型配置不存在，请返回设置页重新选择');
  document.querySelector('#main').innerHTML=`
    <div class="provider-page">
      <a class="back" id="cancel-provider" href="#settings">返回设置</a>
      <div class="page-head"><h1>${p.id?'编辑模型服务':'添加模型服务'}</h1></div>
      <form class="panel" id="provider-form">
        <div class="notice error" id="provider-error" role="alert" hidden></div>
        <label>配置名称<input name="name" value="${esc(p.name)}" placeholder="例如日常零件建模" maxlength="200" required></label>
        <label>API 地址<input name="url" type="url" inputmode="url" autocapitalize="none" spellcheck="false" value="${esc(p.url)}" placeholder="https://服务商地址/v1" required></label>
        <p class="field-note">支持兼容 Chat Completions 的服务。可填写基础地址或完整的 /chat/completions 地址。</p>
        <label>模型名称<input name="model" value="${esc(p.model)}" placeholder="服务商提供的模型 ID" maxlength="200" autocapitalize="none" spellcheck="false" required></label>
        <label>API Key<input name="key" type="password" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="${p.id?'留空保留当前密钥':'粘贴 API Key'}" ${p.id?'':'required'}></label>
        <p class="field-note">${p.id?'输入新密钥将替换原有密钥。':'密钥加密保存在服务端，请通过 HTTPS 提交。'}</p>
        <label class="check"><input name="vision" type="checkbox" ${p.vision?'checked':''}>支持图片输入</label>
        <label class="check"><input name="make_default" type="checkbox" ${p.is_default||!list.length?'checked':''}>设为默认模型</label>
        <details id="provider-advanced"><summary>高级生成设置</summary>
          <label>输出上限（tokens）<input name="max_tokens" inputmode="numeric" type="number" min="1" step="1" value="${esc(p.max_tokens)}" placeholder="使用默认上限"></label>
          <label>推理强度<input name="reasoning_effort" value="${esc(p.reasoning_effort)}" maxlength="40" autocapitalize="none" spellcheck="false" placeholder="使用服务商默认值"></label>
          <p class="field-note">填写服务商支持的设置，留空使用默认值。</p>
        </details>
        <p class="muted">保存时不会调用模型。保存后可在设置中测试连接。</p>
        <button class="primary" id="save-provider">保存到 NAS</button>
      </form>
    </div>`;
  document.querySelector('#provider-form').onsubmit=async event=>{
    event.preventDefault();
    const button=document.querySelector('#save-provider'),error=document.querySelector('#provider-error');
    button.disabled=true;
    button.textContent='正在保存到 NAS…';
    error.hidden=true;
    try{
      const data=Object.fromEntries(new FormData(event.target));
      data.vision=!!data.vision;
      data.make_default=!!data.make_default;
      if(p.id)data.id=p.id;
      data.max_tokens=data.max_tokens?Number(data.max_tokens):null;
      await api('providers',{method:'POST',body:JSON.stringify(data)});
      event.target.elements.key.value='';
      if(!isCurrent())return;
      toast('模型配置已保存，可在会话中选择');
      location.hash='settings';
    }catch(exc){
      if(!isCurrent())return;
      error.textContent=exc.message;
      error.hidden=false;
      error.scrollIntoView({block:'center'});
      button.disabled=false;
      button.textContent='保存到 NAS';
    }
  };
}
