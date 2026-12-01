const lengthUnits={
  mm:1, 毫米:1, cm:10, 厘米:10, m:1000, 米:1000,
  in:25.4, inch:25.4, 英寸:25.4, 'µm':.001, 'μm':.001, 微米:.001
};

export function readDimension(text){
  const match=/^([Ø⌀ΦφRr±]?\s*)([+-]?(?:\d+(?:\.\d+)?|\.\d+))(\s*(?:mm|cm|m|in|inch|µm|μm|毫米|厘米|米|英寸|微米|°|度|%|个|件|处|孔|键)?)$/i.exec(text.trim());
  if(!match)return null;
  const [,prefix,number,suffix]=match;
  const value=Number(number);
  const decimals=(number.split('.')[1]||'').length;
  const unit=suffix.trim().toLowerCase();
  return Number.isFinite(value)?{value,decimals,prefix,suffix,unit,scale:lengthUnits[unit]}:null;
}

function inMillimeters(text){
  const dimension=readDimension(text);
  return dimension?.scale?dimension.value*dimension.scale:0;
}

export function dimensionSketch(canvas,caption,parameters,values,job){
  const context=canvas.getContext('2d');
  const description=[job.name,job.prompt,job.plan?.summary].join(' ');
  const wrist=/手托|腕托/.test(description);
  const plate=!wrist&&/矩形板|方板|平板|板件/.test(description);
  const names=parameters.map(p=>p.name.replace(/\s*[（(]可选[）)]\s*$/,'').trim());
  const indexOf=pattern=>names.findIndex(name=>pattern.test(name));
  const lengthIndex=indexOf(/^(?:(?:手托|腕托|板材|底板|板|零件|外形|整体|主体)?(?:总长|长度|长))$/);
  const depthIndex=indexOf(/^(?:手托|腕托|底板|板材|板|零件|外形|整体|主体)?(?:总宽|宽度|宽|前后深度|深度|进深)$/);
  const frontIndex=wrist
    ? indexOf(/(?:人体|手掌侧|手腕侧|用户侧).*高|^(?:手托|腕托)?(?:前侧|前端|近端|前).*高/)
    : indexOf(/^(?:板材|底板|板|零件|主体)?(?:厚度|厚|高度)$/);
  const backIndex=wrist?indexOf(/(?:靠近?键盘|键盘侧).*高|^(?:手托|腕托)?(?:后侧|后端|远端|后).*高/):frontIndex;
  let holeIndex=indexOf(/^(?:中心|中央)(?:贯穿|通)?孔(?:直径|径)$/);
  if(holeIndex<0&&/(?:中心|中央).{0,10}孔/.test(description))holeIndex=indexOf(/^孔径$|^通孔直径$/);
  const represented=[lengthIndex,depthIndex,frontIndex,backIndex];
  if(plate)represented.push(holeIndex);
  const lengthAt=index=>inMillimeters(values[index]||'');
  let yaw=.48,zoom,focus=-1,pointerX,frame=0;

  function draw(){
    frame=0;
    const width=canvas.clientWidth,height=canvas.clientHeight;
    if(!width||!height)return;
    if(!context){
      caption.textContent='此浏览器无法绘制草模';
      return;
    }
    const density=Math.min(devicePixelRatio||1,2);
    const pixelWidth=Math.round(width*density),pixelHeight=Math.round(height*density);
    if(canvas.width!==pixelWidth||canvas.height!==pixelHeight){
      canvas.width=pixelWidth;
      canvas.height=pixelHeight;
    }
    context.setTransform(density,0,0,density,0,0);
    context.clearRect(0,0,width,height);
    context.lineJoin='round';
    context.lineWidth=1;
    const length=lengthAt(lengthIndex),depth=lengthAt(depthIndex);
    const front=lengthAt(frontIndex),back=lengthAt(backIndex);
    if((plate||wrist)&&Math.min(length,depth,front,back)>0&&(focus<0||represented.includes(focus))){
      drawSolid(width,height,length,depth,front,back);
    }else{
      const firstNumeric=values.findIndex(value=>readDimension(value));
      drawDimension(width,height,focus<0?Math.max(0,firstNumeric):focus);
    }
  }

  function drawSolid(width,height,length,depth,front,back){
    const cos=Math.cos(yaw),sin=Math.sin(yaw);
    const diagonal=Math.hypot(length,depth);
    const fit=Math.min(width*.88/diagonal,height*.78/(diagonal*.42+Math.max(front,back)));
    zoom??=fit*.82;
    const scale=Math.min(zoom,fit);
    const project=([x,y,z])=>[
      width/2+(x*cos-y*sin)*scale,
      height/2+((x*sin+y*cos)*.42-(z-(front+back)/4)*.9)*scale
    ];
    function face(vertices,fill,stroke){
      context.beginPath();
      vertices.forEach((vertex,i)=>{
        const [x,y]=project(vertex);
        if(i)context.lineTo(x,y);
        else context.moveTo(x,y);
      });
      context.closePath();
      context.fillStyle=fill;
      context.fill();
      context.strokeStyle=stroke;
      context.stroke();
    }
    const top=[[-length/2,-depth/2,back],[length/2,-depth/2,back],
      [length/2,depth/2,front],[-length/2,depth/2,front]];
    for(const [first,last] of [[0,1],[1,2],[2,3],[3,0]]){
      const a=top[first],b=top[last];
      if((b[1]-a[1])*sin-(b[0]-a[0])*cos>0){
        face([a,b,[b[0],b[1],0],[a[0],a[1],0]],first%2?'#825235':'#a06842','#d69867');
      }
    }
    face(top,'#d69a69','#ffc492');
    const hole=plate?lengthAt(holeIndex):0;
    const fitsHole=hole>0&&hole<Math.min(length,depth);
    if(fitsHole){
      const rim=Array.from({length:48},(_,i)=>{
        const angle=i*Math.PI/24;
        return [hole/2*Math.cos(angle),hole/2*Math.sin(angle),front];
      });
      face(rim,'#352724','#e4ae87');
    }
    if(wrist)caption.textContent='手托草模 · 外形与斜面';
    else if(hole&&!fitsHole)caption.textContent='板件草模 · 孔径超出板面';
    else caption.textContent=fitsHole?'板件草模 · 外形与中心孔':'板件草模 · 外形';
  }

  function drawDimension(width,height,index){
    const name=names[index],text=values[index];
    const current=readDimension(text);
    const reference=readDimension(parameters[index].reference_value||parameters[index].value||'');
    caption.textContent='局部尺寸示意 · '+name;
    if(!current||!reference){
      context.fillStyle='#dedbd7';
      context.textAlign='center';
      context.font='16px sans-serif';
      context.fillText(text||'待补充',width/2,height/2,width-24);
      return;
    }
    const target=Math.abs(current.value),base=Math.abs(reference.value);
    const ratio=target/Math.max(base||1,target*.52);
    const radius=Math.max(2,ratio*Math.min(width,height)*.21);
    context.beginPath();
    context.strokeStyle='#ffad70';
    context.lineWidth=2;
    if(/孔径|直径|半径|圆角/.test(name)){
      context.arc(width/2,height/2,radius,0,Math.PI*2);
    }else{
      const half=ratio*width*.22;
      context.moveTo(width/2-half,height/2);
      context.lineTo(width/2+half,height/2);
      for(const x of [width/2-half,width/2+half]){
        context.moveTo(x,height/2-7);
        context.lineTo(x,height/2+7);
      }
    }
    context.stroke();
  }

  function schedule(){
    if(!frame)frame=requestAnimationFrame(draw);
  }
  canvas.onpointerdown=event=>{
    pointerX=event.clientX;
    canvas.setPointerCapture(event.pointerId);
  };
  canvas.onpointermove=event=>{
    if(pointerX==null)return;
    yaw+=(event.clientX-pointerX)*.012;
    pointerX=event.clientX;
    schedule();
  };
  canvas.onlostpointercapture=()=>{pointerX=null};
  const resize=new ResizeObserver(()=>{
    zoom=undefined;
    schedule();
  });
  resize.observe(canvas);
  schedule();
  return {
    update(index){focus=index;schedule()},
    dispose(){resize.disconnect();cancelAnimationFrame(frame)}
  };
}
