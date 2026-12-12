import {dimensionSketch,readDimension} from './dimension-sketch.js?v=0.11.0-ios.1';

function sliderFor(text,referenceText){
  const current=readDimension(text);
  if(!current)return null;
  const reference=readDimension(referenceText);
  let referenceValue;
  if(reference?.unit===current.unit)referenceValue=reference.value;
  else if(reference?.scale&&current.scale)referenceValue=reference.value*reference.scale/current.scale;
  const anchor=referenceValue??current.value;
  const count=/^(个|件|处|孔|键)$/.test(current.unit);
  const decimals=Math.max(current.decimals,reference?.unit===current.unit?reference.decimals:0,
    count?0:Math.abs(current.value)<1?2:1);
  const step=10**-decimals;
  const span=Math.max(Math.abs(anchor),10*step);
  const min=Math.floor(Math.min(anchor>0?step:anchor-span,current.value)/step)*step;
  const max=Math.ceil(Math.max(anchor+span,current.value)/step)*step;
  if(decimals>10||!Number.isSafeInteger(Math.round(Math.max(Math.abs(min),max)/step)))return null;
  return {...current,referenceValue,min:Number(min.toFixed(decimals)),max:Number(max.toFixed(decimals)),step};
}

export async function openMeasurementForm(host,job,apply){
  const entry=host.querySelector('[data-edit-measurements]');
  const {mount}=await import('./vendor/iui.js?v=0.11.0');
  if(!entry?.isConnected||host.querySelector('.dimension-editor[open]'))return;
  const parameters=job.plan.measurement_review?.parameters||job.plan.measurement.parameters;
  const dialog=document.createElement('dialog');
  dialog.className='dimension-editor';
  dialog.setAttribute('aria-labelledby','dimension-title');
  dialog.innerHTML=`
    <header><button type="button" aria-label="关闭尺寸调整"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button><h2 id="dimension-title">调整尺寸</h2></header>
    <figure><canvas role="img" aria-labelledby="draft-caption"></canvas><figcaption id="draft-caption"></figcaption></figure>
    <div class="dimension-fields"></div>
    <footer><span role="status"></span><button type="button" class="primary">确认尺寸并建模</button></footer>
  `;
  host.append(dialog);
  const initialState={};
  const values=parameters.map(p=>p.value||p.reference_value||'');
  const specs=parameters.map((p,i)=>sliderFor(values[i],p.reference_value||p.value||''));
  const source=parameters.map((p,i)=>{
    const spec=specs[i],ref=p.reference_value||p.value||'';
    Object.assign(initialState,{
      ['name'+i]:p.name,['hint'+i]:p.measurement_hint||'',['ref'+i]:ref,
      ['v'+i]:spec?.value??null,['prefix'+i]:spec?.prefix||'',['unit'+i]:spec?.suffix||'',
      ['text'+i]:values[i]||'待补充'
    });
    return `<section><strong>{name${i}}</strong>${p.measurement_hint?`<p class="dimension-hint">{hint${i}}</p>`:''}
      ${spec?`<div class="dimension-axis">
        <span class="axis-current">{prefix${i}}{v${i}}{unit${i}}</span>
        <div class="axis-control">
          <div class="axis-rail" aria-hidden="true">
            ${spec.referenceValue!=null?'<span class="axis-tick"></span>':''}
          </div>
          <input type="range" aria-label={name${i}} min="${spec.min}" max="${spec.max}" step="${spec.step}" bind:value={v${i}} />
        </div>
        ${ref?`<span class="axis-ref">参考 {ref${i}}</span>`:''}
      </div>`:`<p>{text${i}}${ref&&ref!==values[i]?`<small> · 参考 {ref${i}}</small>`:''}</p>`}</section>`;
  }).join('\n');
  const fields=dialog.querySelector('.dimension-fields');
  let view,sketch;
  try{
    const scheme=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
    view=mount(fields,{source,initialState,scheme,allowUrl:()=>false});
    view.flush();
    dialog.showModal();
    sketch=dimensionSketch(dialog.querySelector('canvas'),dialog.querySelector('figcaption'),parameters,values,job);
  }catch(error){
    view?.unmount();
    dialog.remove();
    throw error;
  }
  const inputs=[];
  fields.querySelectorAll('section').forEach((section,i)=>{
    const range=section.querySelector('input');
    if(!range)return;
    inputs.push(range);
    const spec=specs[i];
    const percent=value=>100*(value-spec.min)/(spec.max-spec.min)+'%';
    if(spec.referenceValue!=null){
      section.style.setProperty('--reference',percent(spec.referenceValue));
    }
    section.style.setProperty('--current',percent(Number(range.value)));
    range.setAttribute('aria-valuetext',values[i]);
    range.addEventListener('input',()=>{
      values[i]=spec.prefix+range.value+spec.suffix;
      range.setAttribute('aria-valuetext',values[i]);
      section.style.setProperty('--current',percent(Number(range.value)));
      sketch.update(i);
    });
  });
  dialog.addEventListener('close',()=>{
    sketch.dispose();
    view.unmount();
    dialog.remove();
  },{once:true});
  dialog.querySelector('header button').onclick=()=>dialog.close();
  const confirm=dialog.querySelector('footer button');
  const status=dialog.querySelector('[role=status]');
  confirm.onclick=async()=>{
    status.textContent='';
    confirm.disabled=true;
    inputs.forEach(input=>{input.disabled=true});
    try{
      await apply(Object.fromEntries(parameters.map((p,i)=>[p.name,values[i]])));
      if(dialog.open)dialog.close();
    }catch(error){
      status.textContent=error.connection?'暂时无法连接服务端，点击确认可重试。':error.message;
      confirm.disabled=false;
      inputs.forEach(input=>{input.disabled=false});
    }
  };
}
