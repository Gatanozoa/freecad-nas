export function measurementCard(job,esc,canConfirm=false){
  const review=job.plan?.measurement_review;
  const parameters=review?.parameters||job.plan?.measurement?.parameters||[];
  const sources={user:'用户提供',drawing:'图纸标注',estimate:'建议 / 估算',unknown:'待测量'};
  const waiting=job.status==='needs_confirmation';
  const questions=job.plan?.questions||review?.questions||[];
  const assumptions=job.plan?.assumptions||[];
  const rows=parameters.map(p=>`
    <div class="${p.source==='estimate'?'estimated':''}">
      <dt>${esc(p.name)}${p.required?'':'（可选）'}<small>${esc(sources[p.source]||'待确认')}</small></dt>
      <dd>${esc(p.value||'待补充')}<small>参考 ${esc(p.reference_value||p.value||'未提供')}</small></dd>
    </div>`).join('');
  const tips=parameters.filter(p=>p.required&&(!p.value||p.source==='unknown')).map(p=>`
    <div class="measurement-tip"><strong>${esc(p.name)}</strong>
      <p>${esc(p.measurement_hint||'请用卡尺或直尺测量对应位置，并注明单位。')}</p>
    </div>`).join('');
  return `<section class="measurement-card" aria-label="尺寸确认卡片">
    <h3>${waiting?'请确认本次建模尺寸':'还需要这些尺寸或结构信息'}</h3>
    ${waiting&&job.plan?.summary?`<p class="proposal-summary">${esc(job.plan.summary)}</p>`:''}
    ${!waiting&&questions.length?`<ol>${questions.map(q=>`<li>${esc(q)}</li>`).join('')}</ol>`:''}
    ${!waiting?tips:''}
    ${parameters.length?`<dl class="measurement-parameters">${rows}</dl>`:''}
    ${assumptions.length?`<details ${waiting?'open':''}><summary>建模假设与复核建议</summary>
      <ul>${assumptions.map(s=>`<li>${esc(s)}</li>`).join('')}</ul></details>`:''}
    ${!waiting?'<p class="field-note">可回复测量结果或补充清晰图片。</p>':''}
    ${canConfirm&&parameters.length?'<button type="button" class="primary" data-edit-measurements>预览与确认尺寸</button>':''}
  </section>`;
}
